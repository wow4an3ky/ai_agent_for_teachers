"""Извлечение текста для сохранённых вложений и запись результата в БД."""

import logging
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import Attachment
from app.services.extraction.extractors import Extraction, extract

log = logging.getLogger(__name__)


@dataclass
class ExtractSummary:
    total: int = 0
    ok: int = 0
    empty: int = 0
    unsupported: int = 0
    error: int = 0


def extract_pending(
    db: Session,
    storage_dir: Path,
    *,
    limit: int = 50,
    force: bool = False,
    attachment_id: int | None = None,
) -> ExtractSummary:
    """Обрабатывает вложения, для которых извлечение ещё не выполнялось.

    force=True повторяет извлечение заново (например, после обновления извлекателя).
    Каждое вложение сохраняется отдельным коммитом: сбой одного не блокирует остальные.
    """
    query = select(Attachment.id).order_by(Attachment.id)
    if attachment_id is not None:
        query = query.where(Attachment.id == attachment_id)
    elif not force:
        query = query.where(Attachment.file_metadata_json.is_(None))
    ids = list(db.scalars(query.limit(limit)))

    summary = ExtractSummary()
    for aid in ids:
        att = db.get(Attachment, aid)
        try:
            data = (storage_dir / att.storage_path).read_bytes()
            result = extract(att.filename, data)
        except OSError:
            result = Extraction(kind="unknown", status="error", error="file_missing")

        old_text = storage_dir / att.extracted_text_path if att.extracted_text_path else None
        text_rel = None
        if result.text:
            text_rel = f"extracted/{att.id}.txt"
            target = storage_dir / text_rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(result.text, encoding="utf-8")
        elif old_text is not None:
            old_text.unlink(missing_ok=True)  # при повторном извлечении текста больше нет

        att.extracted_text_path = text_rel
        att.file_metadata_json = result.to_json()
        db.commit()

        summary.total += 1
        setattr(summary, result.status, getattr(summary, result.status) + 1)
    return summary
