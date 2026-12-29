from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from app.api.deps import DbSession
from app.core.config import get_settings
from app.services.retention import MIN_DAYS, run_retention

router = APIRouter(tags=["admin"])


class RetentionOut(BaseModel):
    dry_run: bool
    cutoff: datetime
    submissions: int
    files_deleted: int
    attachments_deleted: int
    fingerprints_deleted: int
    emails_anonymized: int


@router.post("/admin/retention/run", response_model=RetentionOut)
def retention(db: DbSession, older_than_days: int = Query(..., ge=MIN_DAYS),
              dry_run: bool = True):
    """Удаляет файлы и персональные поля старых сдач. По умолчанию dry_run=true: только подсчёт."""
    try:
        summary = run_retention(db, Path(get_settings().storage_dir),
                                older_than_days=older_than_days, dry_run=dry_run)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return RetentionOut(**summary.__dict__)
