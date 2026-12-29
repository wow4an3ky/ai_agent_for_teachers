"""Конвейер обработки: приём писем -> сдачи -> файлы -> тесты -> добросовестность -> оценки.

Каждый шаг изолирован: сбой одного не останавливает остальные. Обращения к Gmail повторяются
с нарастающей паузой. Одновременно выполняется только один конвейер.
"""

import logging
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.retry import retry
from app.database.models import PipelineRun
from app.integrity.config import IntegrityConfig
from app.sandbox.results import Limits
from app.services.extraction.pending import extract_pending
from app.services.gmail_sync import sync_gmail
from app.services.grading_service import compute_pending
from app.services.integrity_service import analyze_pending
from app.services.sandbox_service import run_pending
from app.services.submission_processing import process_pending

log = logging.getLogger(__name__)
STALE_MINUTES = 30  # «зависший» запуск перестаёт блокировать новые


@dataclass
class StepResult:
    name: str
    ok: bool
    duration_ms: int = 0
    counts: dict = field(default_factory=dict)
    error: str | None = None
    skipped: bool = False

    def to_json(self) -> dict:
        return {"name": self.name, "ok": self.ok, "skipped": self.skipped,
                "duration_ms": self.duration_ms, "counts": self.counts, "error": self.error}


@dataclass
class PipelineResult:
    run_id: int | None
    status: str  # ok | partial | failed | skipped
    steps: list[StepResult] = field(default_factory=list)
    skipped_reason: str | None = None


def limits_from(settings: Settings) -> Limits:
    return Limits(timeout_s=settings.sandbox_timeout_seconds, memory_mb=settings.sandbox_memory_mb,
                  cpus=settings.sandbox_cpus, pids=settings.sandbox_pids_limit)


def _is_running(db: Session, now: datetime) -> bool:
    cutoff = now - timedelta(minutes=STALE_MINUTES)
    return db.scalar(select(PipelineRun.id).where(
        PipelineRun.status == "running", PipelineRun.started_at >= cutoff)) is not None


def _final_status(steps: list[StepResult]) -> str:
    done = [s for s in steps if not s.skipped]
    failed = [s for s in done if not s.ok]
    if not failed:
        return "ok"
    return "failed" if len(failed) == len(done) else "partial"


def run_pipeline(
    db: Session, *, storage_dir: Path, gmail_client, runner, settings: Settings,
    integrity_cfg: IntegrityConfig, trigger: str = "api", sleep=time.sleep,
    now: datetime | None = None,
) -> PipelineResult:
    now = now or datetime.now(UTC)
    if _is_running(db, now):
        return PipelineResult(None, "skipped", skipped_reason="Конвейер уже выполняется")

    run = PipelineRun(trigger=trigger, status="running")
    db.add(run)
    db.commit()
    run_id = run.id

    def step(name: str, fn) -> StepResult:
        started = time.monotonic()
        try:
            counts = fn()
            skipped = isinstance(counts, dict) and counts.pop("_skipped", False)
            return StepResult(name, True, int((time.monotonic() - started) * 1000),
                              counts or {}, None, skipped)
        except Exception as exc:
            db.rollback()
            log.exception("Шаг конвейера %s завершился ошибкой", name)
            return StepResult(name, False, int((time.monotonic() - started) * 1000), {},
                              f"{type(exc).__name__}: {str(exc)[:200]}")

    def skipped(reason: str) -> dict:
        return {"_skipped": True, "reason": reason}

    def do_sync() -> dict:
        if gmail_client is None:
            return skipped("Gmail не подключён (запустите scripts/gmail_auth.py)")
        r = retry(
            lambda: sync_gmail(db, gmail_client, settings.gmail_query, settings.gmail_max_messages),
            attempts=3, sleep=sleep, on_retry=lambda *_: db.rollback())
        return {"created": r.created, "skipped": r.skipped, "failed": r.failed}

    def do_process() -> dict:
        if gmail_client is None:
            return skipped("нет подключения к Gmail")
        outcomes = process_pending(
            db, gmail_client, storage_dir, limit=200,
            max_attachment_bytes=settings.max_attachment_mb * 1024 * 1024,
            max_attachments=settings.max_attachments_per_email)
        c = Counter(o.result for o in outcomes)
        return {"processed": c["processed"], "unknown_sender": c["unknown_sender"],
                "failed": c["failed"]}

    def do_extract() -> dict:
        s = extract_pending(db, storage_dir, limit=500)
        return {"total": s.total, "ok": s.ok, "empty": s.empty, "unsupported": s.unsupported,
                "error": s.error}

    def do_tests() -> dict:
        if runner is None:
            return skipped("песочница отключена")
        health = runner.health() if hasattr(runner, "health") else {}
        if health and not (health.get("docker_available") and health.get("image_present")):
            return skipped(health.get("detail") or "Docker или образ песочницы недоступны")
        s = run_pending(db, runner, storage_dir, limits_from(settings), limit=50,
                        image=settings.sandbox_image)
        return {"total": s.total, **s.by_status, "failed_ids": len(s.failed_submission_ids)}

    def do_integrity() -> dict:
        s = analyze_pending(db, storage_dir, integrity_cfg, limit=100)
        return {"analyzed": s.analyzed, "signals": s.signals, "flagged": s.flagged,
                "failed": len(s.failed_submission_ids)}

    def do_grades() -> dict:
        s = compute_pending(db)
        return {"computed": s.computed, "unchanged": s.unchanged, "skipped": s.skipped}

    steps = [step("gmail_sync", do_sync), step("process_emails", do_process),
             step("extract_files", do_extract), step("run_tests", do_tests),
             step("integrity", do_integrity), step("grades", do_grades)]
    status = _final_status(steps)

    row = db.get(PipelineRun, run_id)
    row.status = status
    row.finished_at = datetime.now(UTC)
    row.steps_json = [s.to_json() for s in steps]
    failed = [s for s in steps if not s.ok]
    row.error = "; ".join(f"{s.name}: {s.error}" for s in failed)[:1000] or None
    db.commit()
    return PipelineResult(run_id, status, steps)
