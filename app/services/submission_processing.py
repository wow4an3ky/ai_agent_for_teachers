"""Превращает сохранённое письмо в зарегистрированную сдачу.

Порядок: студент -> подлинность -> задание по коду в теме -> вложения -> опоздание ->
номер попытки -> засчитываемая попытка. Обработка письма атомарна: при сбое не остаётся
ни сдачи, ни файлов, и письмо можно безопасно обработать повторно (retry_failed).
"""

import hashlib
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database.models import (
    Assignment,
    Attachment,
    Email,
    Enrollment,
    ProcessingEvent,
    Student,
    Submission,
)
from app.database.models.enums import (
    EmailAuthStatus,
    EmailProcessingStatus,
    LatePolicy,
    SubmissionStatus,
)
from app.database.models.people import normalize_email
from app.integrations.gmail.parser import parse_message
from app.services.assignment_codes import match_codes, normalize_code
from app.services.submission_rules import Attempt, as_utc, choose_counted, compute_lateness

log = logging.getLogger(__name__)

MAX_ATTEMPT_RETRIES = 3


@dataclass
class ProcessOutcome:
    email_id: int
    result: str  # processed | unknown_sender | failed
    submission_id: int | None = None
    submission_status: str | None = None


@dataclass
class _Saved:
    filename: str
    mime_type: str | None
    size: int
    sha256: str
    rel_path: str


@dataclass
class _Events:
    items: list[tuple[str, str, dict]] = field(default_factory=list)

    def add(self, stage: str, status: str, **details) -> None:
        self.items.append((stage, status, details))


def _next_attempt_no(db: Session, student_id: int, assignment_id: int) -> int:
    current = db.scalar(
        select(func.max(Submission.attempt_no)).where(
            Submission.student_id == student_id, Submission.assignment_id == assignment_id
        )
    )
    return (current or 0) + 1


def _safe_ext(filename: str) -> str:
    ext = Path(filename).suffix.lower()
    return ext if re.fullmatch(r"\.[a-z0-9]{1,10}", ext) else ""


def _enrollment_active(e: Enrollment, at) -> bool:
    at = as_utc(at)
    if e.active_from is not None and as_utc(e.active_from) > at:
        return False
    return not (e.active_to is not None and as_utc(e.active_to) < at)


def _create_submission(db: Session, **fields) -> Submission:
    """Создаёт сдачу с номером попытки. При гонке (UNIQUE) повторяет с новым номером.

    Перед вызовом в транзакции нет других записей, поэтому rollback ничего не теряет.
    """
    assignment_id = fields["assignment_id"]
    if assignment_id is None:
        sub = Submission(attempt_no=1, **fields)
        db.add(sub)
        db.flush()
        return sub
    for _ in range(MAX_ATTEMPT_RETRIES):
        sub = Submission(
            attempt_no=_next_attempt_no(db, fields["student_id"], assignment_id), **fields
        )
        db.add(sub)
        try:
            db.flush()
            return sub
        except IntegrityError:
            db.rollback()
    raise RuntimeError("Не удалось выделить номер попытки")


def _recount(db: Session, student_id: int, assignment: Assignment) -> None:
    subs = db.scalars(
        select(Submission)
        .where(Submission.student_id == student_id, Submission.assignment_id == assignment.id)
        .order_by(Submission.attempt_no)
    ).all()
    attempts = [
        Attempt(
            attempt_no=s.attempt_no,
            eligible=(
                s.status == SubmissionStatus.REGISTERED
                and not (s.is_late and assignment.late_policy == LatePolicy.REJECT)
            ),
            is_late=s.is_late,
        )
        for s in subs
    ]
    chosen = choose_counted(attempts, assignment.counted_attempt_policy)
    for s in subs:
        s.is_counted = s.attempt_no == chosen


def process_email(
    db: Session,
    client,
    email: Email,
    storage_dir: Path,
    max_attachment_bytes: int,
    max_attachments: int,
) -> ProcessOutcome:
    email_id = email.id
    events = _Events()

    # 1. Студент по адресу отправителя
    student = db.scalar(
        select(Student).where(Student.email_normalized == normalize_email(email.sender))
    )
    if student is None:
        email.processing_status = EmailProcessingStatus.UNKNOWN_SENDER
        db.add(ProcessingEvent(stage="identify_student", status="unknown_sender",
                               details_json={"email_id": email_id}))
        db.commit()
        return ProcessOutcome(email_id, "unknown_sender")
    student_id = student.id
    reply_differs = bool(
        email.reply_to and normalize_email(email.reply_to) != normalize_email(email.sender)
    )
    events.add("identify_student", "ok", student_id=student_id, reply_to_differs=reply_differs)

    # 2. Подлинность отправителя (проверена при синхронизации)
    verified = email.auth_status == EmailAuthStatus.VERIFIED
    events.add("verify_sender", email.auth_status.value)

    # 3. Задание по коду в теме среди заданий групп студента
    received_at = email.received_at
    group_ids = [
        e.group_id
        for e in db.scalars(select(Enrollment).where(Enrollment.student_id == student_id))
        if _enrollment_active(e, received_at)
    ]
    by_code: dict[str, list[Assignment]] = {}
    if group_ids:
        for a in db.scalars(
            select(Assignment).where(Assignment.group_id.in_(group_ids), Assignment.code.is_not(None))
        ):
            by_code.setdefault(normalize_code(a.code), []).append(a)
    matched = match_codes(email.subject or "", by_code.keys())
    candidates = [a for code in matched for a in by_code[code]]
    assignment = candidates[0] if len(candidates) == 1 else None
    events.add(
        "resolve_assignment",
        "ok" if assignment else ("ambiguous" if candidates else "not_found"),
        matched_codes=matched,
        assignment_id=assignment.id if assignment else None,
    )

    # 4. Вложения: на диск, с хеш-суммой. Сбой откатывает и удаляет всё записанное.
    parsed = parse_message(client.get_message(email.external_message_id))
    written: list[Path] = []
    saved: list[_Saved] = []
    try:
        for idx, att in enumerate(parsed.attachments[:max_attachments], start=1):
            if att.attachment_id is None:
                events.add("attachment", "skipped", filename=att.filename, reason="no_attachment_id")
                continue
            if att.size > max_attachment_bytes:
                events.add("attachment", "skipped", filename=att.filename, reason="too_large")
                continue
            data = client.get_attachment(email.external_message_id, att.attachment_id)
            if len(data) > max_attachment_bytes:
                events.add("attachment", "skipped", filename=att.filename, reason="too_large")
                continue
            sha = hashlib.sha256(data).hexdigest()
            rel = f"emails/{email_id}/{idx}_{sha[:8]}{_safe_ext(att.filename)}"
            path = storage_dir / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            written.append(path)
            saved.append(_Saved(att.filename, att.mime_type, len(data), sha, rel))
        if len(parsed.attachments) > max_attachments:
            events.add("attachment", "skipped", reason="too_many", limit=max_attachments)

        # 5. Статус сдачи
        if not verified:
            status = SubmissionStatus.NEEDS_IDENTITY_CHECK
        elif assignment is None:
            status = SubmissionStatus.NEEDS_ASSIGNMENT
        elif not saved:
            status = SubmissionStatus.INCOMPLETE
        else:
            status = SubmissionStatus.REGISTERED

        # 6. Опоздание
        is_late, late_minutes = (False, 0)
        if assignment is not None:
            is_late, late_minutes = compute_lateness(
                received_at, assignment.deadline_utc, assignment.grace_minutes
            )
            events.add("deadline", "late" if is_late else "on_time", late_minutes=late_minutes)

        # 7. Сдача и попытка
        sub = _create_submission(
            db,
            student_id=student_id,
            assignment_id=assignment.id if assignment else None,
            email_id=email_id,
            status=status,
            submitted_at=received_at,
            is_late=is_late,
            late_minutes=late_minutes,
            is_counted=False,
        )
        for s in saved:
            db.add(Attachment(submission_id=sub.id, filename=s.filename, mime_type=s.mime_type,
                              size_bytes=s.size, sha256=s.sha256, storage_path=s.rel_path))
        if assignment is not None:
            _recount(db, student_id, assignment)
        events.add("count_attempt", "ok", attempt_no=sub.attempt_no, is_counted=sub.is_counted)
        for stage, st, details in events.items:
            db.add(ProcessingEvent(submission_id=sub.id, stage=stage, status=st,
                                   details_json={"email_id": email_id, **details}))
        email_row = db.get(Email, email_id)
        email_row.processing_status = EmailProcessingStatus.PROCESSED
        db.commit()
        return ProcessOutcome(email_id, "processed", sub.id, sub.status.value)
    except Exception:
        for p in written:
            p.unlink(missing_ok=True)
        raise


def process_pending(
    db: Session,
    client,
    storage_dir: Path,
    *,
    limit: int = 50,
    retry_failed: bool = False,
    max_attachment_bytes: int = 10 * 1024 * 1024,
    max_attachments: int = 10,
) -> list[ProcessOutcome]:
    statuses = [EmailProcessingStatus.PENDING]
    if retry_failed:
        statuses.append(EmailProcessingStatus.FAILED)
    email_ids = list(
        db.scalars(
            select(Email.id)
            .where(Email.processing_status.in_(statuses))
            .order_by(Email.received_at, Email.id)
            .limit(limit)
        )
    )
    outcomes: list[ProcessOutcome] = []
    for email_id in email_ids:
        try:
            email = db.get(Email, email_id)
            outcomes.append(
                process_email(db, client, email, storage_dir, max_attachment_bytes, max_attachments)
            )
        except Exception as exc:
            db.rollback()
            log.exception("Не удалось обработать письмо %s", email_id)
            db.execute(
                update(Email).where(Email.id == email_id)
                .values(processing_status=EmailProcessingStatus.FAILED)
            )
            db.add(ProcessingEvent(stage="process_email", status="failed",
                                   details_json={"email_id": email_id, "error": type(exc).__name__}))
            db.commit()
            outcomes.append(ProcessOutcome(email_id, "failed"))
    return outcomes
