"""Хранение данных: удаление файлов и обезличивание старых сдач."""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.database.models import (
    Attachment,
    Email,
    RetentionLog,
    SandboxRun,
    Submission,
    SubmissionFingerprint,
)

log = logging.getLogger(__name__)
REDACTED = "[удалено]"
MIN_DAYS = 30


@dataclass
class RetentionSummary:
    dry_run: bool
    cutoff: datetime
    submissions: int = 0
    files_deleted: int = 0
    attachments_deleted: int = 0
    fingerprints_deleted: int = 0
    emails_anonymized: int = 0


def _unlink(storage_dir: Path, rel: str | None) -> bool:
    if not rel:
        return False
    path = (storage_dir / rel).resolve()
    if storage_dir.resolve() not in path.parents:  # защита: только внутри хранилища
        return False
    try:
        path.unlink()
        return True
    except OSError:
        return False


def run_retention(db: Session, storage_dir: Path, *, older_than_days: int,
                  dry_run: bool = True, now: datetime | None = None) -> RetentionSummary:
    """Удаляет вложения, извлечённый текст, отпечатки и персональные поля писем для сдач старше срока.

    Оценки, решения преподавателя и сигналы добросовестности сохраняются (они не содержат кода работ).
    """
    if older_than_days < MIN_DAYS:
        raise ValueError(f"Срок хранения не меньше {MIN_DAYS} дней")
    now = now or datetime.now(UTC)
    cutoff = now - timedelta(days=older_than_days)
    summary = RetentionSummary(dry_run=dry_run, cutoff=cutoff)

    for sub in db.scalars(select(Submission).order_by(Submission.id)).all():
        submitted = sub.submitted_at if sub.submitted_at.tzinfo else sub.submitted_at.replace(tzinfo=UTC)
        if submitted >= cutoff:
            continue
        atts = db.scalars(select(Attachment).where(Attachment.submission_id == sub.id)).all()
        prints = db.scalars(select(SubmissionFingerprint).where(
            SubmissionFingerprint.submission_id == sub.id)).all()
        email = db.get(Email, sub.email_id) if sub.email_id else None
        needs_email = email is not None and email.sender != REDACTED
        if not (atts or prints or needs_email):
            continue  # уже очищено
        summary.submissions += 1
        summary.attachments_deleted += len(atts)
        summary.fingerprints_deleted += len(prints)
        summary.emails_anonymized += int(needs_email)
        if dry_run:
            summary.files_deleted += sum(bool(a.storage_path) + bool(a.extracted_text_path) for a in atts)
            continue
        for att in atts:
            summary.files_deleted += _unlink(storage_dir, att.storage_path)
            summary.files_deleted += _unlink(storage_dir, att.extracted_text_path)
        db.execute(delete(Attachment).where(Attachment.submission_id == sub.id))
        db.execute(delete(SubmissionFingerprint).where(SubmissionFingerprint.submission_id == sub.id))
        for run in db.scalars(select(SandboxRun).where(SandboxRun.submission_id == sub.id)):
            run.output_tail = None
            run.report_json = None
        if needs_email:
            email.sender, email.reply_to, email.subject = REDACTED, None, None
            email.auth_results_json = None
        db.add(RetentionLog(entity_type="submission", entity_id=sub.id, action="purged"))
    if not dry_run:
        db.commit()
    return summary
