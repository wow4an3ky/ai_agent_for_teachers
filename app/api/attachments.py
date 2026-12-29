from pathlib import Path

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from app.api.deps import DbSession
from app.api.schemas import AttachmentOut
from app.core.config import get_settings
from app.database.models import Attachment
from app.services.extraction.pending import extract_pending

router = APIRouter(prefix="/attachments", tags=["attachments"])


class ExtractOut(BaseModel):
    total: int
    ok: int
    empty: int
    unsupported: int
    error: int


class AttachmentTextOut(BaseModel):
    attachment_id: int
    chars: int
    shown_chars: int
    text: str


@router.post("/extract", response_model=ExtractOut)
def run_extraction(
    db: DbSession,
    limit: int = Query(50, ge=1, le=500),
    force: bool = False,
    attachment_id: int | None = None,
):
    """Извлекает текст и метаданные из вложений, которые ещё не обрабатывались."""
    summary = extract_pending(
        db, Path(get_settings().storage_dir), limit=limit, force=force, attachment_id=attachment_id
    )
    return ExtractOut(**summary.__dict__)


@router.get("/{attachment_id}", response_model=AttachmentOut)
def get_attachment(attachment_id: int, db: DbSession):
    att = db.get(Attachment, attachment_id)
    if att is None:
        raise HTTPException(404, "Вложение не найдено")
    return att


@router.get("/{attachment_id}/text", response_model=AttachmentTextOut)
def get_attachment_text(
    attachment_id: int, db: DbSession, max_chars: int = Query(100_000, ge=1, le=1_000_000)
):
    att = db.get(Attachment, attachment_id)
    if att is None:
        raise HTTPException(404, "Вложение не найдено")
    if not att.extracted_text_path:
        raise HTTPException(404, "Текст не извлечён")
    path = Path(get_settings().storage_dir) / att.extracted_text_path
    if not path.exists():
        raise HTTPException(404, "Файл с текстом не найден")
    text = path.read_text(encoding="utf-8")
    return AttachmentTextOut(
        attachment_id=att.id, chars=len(text), shown_chars=min(len(text), max_chars),
        text=text[:max_chars],
    )
