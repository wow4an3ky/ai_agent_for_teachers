from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select

from app.api.deps import DbSession
from app.api.sandbox import get_sandbox_runner
from app.core.config import get_settings
from app.database.models import PipelineRun
from app.services.integrity_service import config_from_settings
from app.services.pipeline import run_pipeline

router = APIRouter(tags=["pipeline"])


def get_optional_gmail_client():
    """Клиент Gmail или None, если вход ещё не выполнен (тогда шаги с Gmail пропускаются)."""
    try:
        from app.integrations.gmail.auth import CredentialsMissing, build_service
        from app.integrations.gmail.client import GmailClient

        return GmailClient(build_service())
    except (CredentialsMissing, ImportError):
        return None


class StepOut(BaseModel):
    name: str
    ok: bool
    skipped: bool
    duration_ms: int
    counts: dict
    error: str | None


class PipelineOut(BaseModel):
    run_id: int | None
    status: str
    skipped_reason: str | None
    steps: list[StepOut]


class PipelineRunOut(BaseModel):
    id: int
    trigger: str
    status: str
    started_at: datetime
    finished_at: datetime | None
    steps: list[dict] | None
    error: str | None


@router.post("/pipeline/run", response_model=PipelineOut)
def pipeline_run(db: DbSession, gmail=Depends(get_optional_gmail_client),
                 runner=Depends(get_sandbox_runner)):
    """Один проход: письма -> сдачи -> файлы -> тесты -> добросовестность -> оценки.

    Для постоянной работы используйте воркер: python -m app.worker
    """
    settings = get_settings()
    result = run_pipeline(db, storage_dir=Path(settings.storage_dir), gmail_client=gmail,
                          runner=runner, settings=settings,
                          integrity_cfg=config_from_settings(settings), trigger="api")
    return PipelineOut(run_id=result.run_id, status=result.status,
                       skipped_reason=result.skipped_reason,
                       steps=[StepOut(**s.to_json()) for s in result.steps])


@router.get("/pipeline/runs", response_model=list[PipelineRunOut])
def pipeline_runs(db: DbSession, limit: int = Query(20, ge=1, le=200)):
    rows = db.scalars(select(PipelineRun).order_by(PipelineRun.id.desc()).limit(limit)).all()
    return [PipelineRunOut(id=r.id, trigger=r.trigger, status=r.status, started_at=r.started_at,
                           finished_at=r.finished_at, steps=r.steps_json, error=r.error)
            for r in rows]
