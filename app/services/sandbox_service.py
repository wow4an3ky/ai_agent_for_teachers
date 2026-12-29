"""Запуск тестов преподавателя против сдачи студента."""

import ast
import hashlib
import logging
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from app.database.models import (
    Assignment,
    Attachment,
    ProcessingEvent,
    SandboxRun,
    Submission,
)
from app.database.models.enums import SubmissionStatus
from app.sandbox.results import Limits, RunOutcome, RunStatus
from app.sandbox.workspace import build_workspace, materialize

log = logging.getLogger(__name__)

TESTS_FILENAME = "test_assignment.py"
MAX_TESTS_BYTES = 200_000
MAX_REPORT_TESTS = 200
RUNNER_VERSION = "1"


class SandboxError(Exception):
    """Ошибка, понятная пользователю (например, у задания нет тестов)."""


@dataclass
class RunPendingSummary:
    total: int = 0
    by_status: dict[str, int] = field(default_factory=dict)
    failed_submission_ids: list[int] = field(default_factory=list)


# ---------------------------------------------------------------- тесты задания
def validate_tests_source(content: bytes) -> str:
    if len(content) > MAX_TESTS_BYTES:
        raise SandboxError(f"Файл слишком большой (максимум {MAX_TESTS_BYTES // 1000} КБ)")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise SandboxError("Файл должен быть в кодировке UTF-8") from None
    try:
        tree = ast.parse(text)
    except SyntaxError as exc:
        raise SandboxError(f"Синтаксическая ошибка в тестах: строка {exc.lineno}") from None
    has_tests = any(
        isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef) and n.name.startswith("test")
        for n in ast.walk(tree)
    )
    if not has_tests:
        raise SandboxError("В файле нет ни одной функции, имя которой начинается с test")
    return text


def store_tests(db: Session, assignment: Assignment, content: bytes, storage_dir: Path) -> None:
    text = validate_tests_source(content)
    rel = f"tests/{assignment.id}/{TESTS_FILENAME}"
    target = storage_dir / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    assignment.tests_path = rel
    assignment.tests_sha256 = hashlib.sha256(text.encode("utf-8")).hexdigest()
    db.commit()


# ---------------------------------------------------------------- запуск
def _trim(outcome: RunOutcome) -> dict:
    tests = []
    for t in outcome.tests[:MAX_REPORT_TESTS]:
        tests.append({k: (v[:600] if isinstance(v, str) else v) for k, v in t.items()})
    return {
        "tests": tests,
        "collection_errors": [
            {k: (v[:600] if isinstance(v, str) else v) for k, v in e.items()}
            for e in outcome.collection_errors[:20]
        ],
    }


def run_submission_tests(
    db: Session, submission: Submission, runner, storage_dir: Path, limits: Limits, image: str = ""
) -> SandboxRun:
    assignment = db.get(Assignment, submission.assignment_id) if submission.assignment_id else None
    if assignment is None or not assignment.tests_path:
        raise SandboxError("У задания нет тестов: загрузите файл через PUT /assignments/{id}/tests")
    tests_file = storage_dir / assignment.tests_path
    if not tests_file.exists():
        raise SandboxError("Файл с тестами задания не найден на диске")

    files = []
    for att in db.scalars(select(Attachment).where(Attachment.submission_id == submission.id)):
        try:
            files.append((att.filename, (storage_dir / att.storage_path).read_bytes()))
        except OSError:
            log.warning("Файл вложения %s не найден", att.id)
    ws = build_workspace(files)

    if not ws.has_python:
        outcome = RunOutcome(RunStatus.NO_SOLUTION)
    else:
        tmp_root = storage_dir / "sandbox_tmp"
        tmp_root.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix="ws_", dir=tmp_root))
        try:
            materialize(ws, work)
            try:
                outcome = runner.run_pytest(work, tests_file.parent, limits)
            except Exception as exc:
                log.exception("Сбой запуска песочницы")
                outcome = RunOutcome(RunStatus.RUNNER_ERROR, output_tail=type(exc).__name__)
        finally:
            shutil.rmtree(work, ignore_errors=True)

    report = _trim(outcome)
    report["workspace_files"] = sorted(ws.files)[:100]
    report["workspace_notes"] = ws.notes[:50]
    run = SandboxRun(
        submission_id=submission.id,
        status=outcome.status,
        passed=outcome.passed, failed=outcome.failed, errors=outcome.errors,
        skipped=outcome.skipped, total=outcome.total,
        duration_ms=outcome.duration_ms, exit_code=outcome.exit_code,
        report_json=report,
        output_tail=outcome.output_tail[-20_000:] if outcome.output_tail else None,
        tests_sha256=assignment.tests_sha256,
        image=image or None,
    )
    db.add(run)
    db.add(ProcessingEvent(
        submission_id=submission.id, stage="run_tests", status=outcome.status.value,
        details_json={"passed": outcome.passed, "total": outcome.total,
                      "duration_ms": outcome.duration_ms, "runner_version": RUNNER_VERSION},
    ))
    db.commit()
    db.refresh(run)
    return run


def run_pending(
    db: Session, runner, storage_dir: Path, limits: Limits, *, limit: int = 20, image: str = ""
) -> RunPendingSummary:
    """Запускает тесты для принятых сдач, у которых ещё не было запусков."""
    query = (
        select(Submission)
        .join(Assignment, Submission.assignment_id == Assignment.id)
        .where(
            Submission.status == SubmissionStatus.REGISTERED,
            Assignment.tests_path.is_not(None),
            ~exists().where(SandboxRun.submission_id == Submission.id),
        )
        .order_by(Submission.id)
        .limit(limit)
    )
    summary = RunPendingSummary()
    for sub in db.scalars(query).all():
        sub_id = sub.id
        try:
            run = run_submission_tests(db, sub, runner, storage_dir, limits, image)
        except Exception:
            db.rollback()
            log.exception("Не удалось запустить тесты для сдачи %s", sub_id)
            summary.failed_submission_ids.append(sub_id)
            continue
        summary.total += 1
        key = run.status.value
        summary.by_status[key] = summary.by_status.get(key, 0) + 1
    return summary
