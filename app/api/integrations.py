from collections import Counter
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from app.api.deps import DbSession
from app.core.config import get_settings
from app.services.extraction.pending import extract_pending
from app.services.gmail_sync import sync_gmail
from app.services.submission_processing import process_pending

router = APIRouter(prefix="/integrations/gmail", tags=["integrations"])


def get_gmail_client():
    from app.integrations.gmail.auth import CredentialsMissing, build_service
    from app.integrations.gmail.client import GmailClient

    try:
        return GmailClient(build_service())
    except CredentialsMissing as exc:
        raise HTTPException(503, str(exc)) from exc


class SyncOut(BaseModel):
    created: int
    skipped: int
    failed: int
    failed_ids: list[str]


@router.post("/sync", response_model=SyncOut)
def gmail_sync(
    db: DbSession,
    client=Depends(get_gmail_client),
    query: str | None = None,
    max_messages: int | None = Query(None, ge=1, le=500),
):
    settings = get_settings()
    result = sync_gmail(
        db,
        client,
        query or settings.gmail_query,
        max_messages or settings.gmail_max_messages,
    )
    return SyncOut(**result.__dict__)


class ProcessOut(BaseModel):
    processed: int
    unknown_sender: int
    failed: int
    by_status: dict[str, int]
    failed_email_ids: list[int]
    extracted: int = 0


@router.post("/process", response_model=ProcessOut)
def gmail_process(
    db: DbSession,
    client=Depends(get_gmail_client),
    limit: int = Query(50, ge=1, le=500),
    retry_failed: bool = False,
    extract: bool = True,
):
    """Превращает сохранённые письма в сдачи: студент, задание, вложения, опоздание, попытка."""
    settings = get_settings()
    outcomes = process_pending(
        db,
        client,
        Path(settings.storage_dir),
        limit=limit,
        retry_failed=retry_failed,
        max_attachment_bytes=settings.max_attachment_mb * 1024 * 1024,
        max_attachments=settings.max_attachments_per_email,
    )
    extracted = 0
    if extract and any(o.result == "processed" for o in outcomes):
        extracted = extract_pending(db, Path(settings.storage_dir)).total
    by_result = Counter(o.result for o in outcomes)
    return ProcessOut(
        processed=by_result["processed"],
        unknown_sender=by_result["unknown_sender"],
        failed=by_result["failed"],
        by_status=dict(Counter(o.submission_status for o in outcomes if o.submission_status)),
        failed_email_ids=[o.email_id for o in outcomes if o.result == "failed"],
        extracted=extracted,
    )
