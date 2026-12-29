import logging
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database.models import Email
from app.database.models.enums import EmailProcessingStatus
from app.integrations.gmail.parser import parse_message
from app.services.email_auth import evaluate_sender_auth

log = logging.getLogger(__name__)
PROVIDER = "gmail"


@dataclass
class SyncResult:
    created: int = 0
    skipped: int = 0
    failed: int = 0
    failed_ids: list[str] = field(default_factory=list)


def sync_gmail(db: Session, client, query: str, max_messages: int) -> SyncResult:
    """Идемпотентно сохраняет метаданные новых писем. Уже известные письма пропускаются."""
    result = SyncResult()
    ids = client.list_message_ids(query, max_messages)
    if not ids:
        return result

    known = set(
        db.scalars(
            select(Email.external_message_id).where(
                Email.provider == PROVIDER, Email.external_message_id.in_(ids)
            )
        )
    )
    result.skipped = len(known)

    for message_id in reversed(ids):  # от старых к новым
        if message_id in known:
            continue
        try:
            parsed = parse_message(client.get_message(message_id))
            auth_status, auth_details = evaluate_sender_auth(parsed.auth_headers, parsed.sender)
            db.add(
                Email(
                    provider=PROVIDER,
                    external_message_id=parsed.external_message_id,
                    rfc_message_id=(parsed.rfc_message_id or "")[:500] or None,
                    sender=parsed.sender[:320],
                    reply_to=parsed.reply_to[:320] if parsed.reply_to else None,
                    subject=parsed.subject,
                    received_at=parsed.received_at,
                    auth_status=auth_status,
                    auth_results_json=auth_details,
                    processing_status=EmailProcessingStatus.PENDING,
                )
            )
            db.commit()
            result.created += 1
        except IntegrityError:
            db.rollback()  # параллельная синхронизация уже сохранила это письмо
            result.skipped += 1
        except Exception:
            db.rollback()
            log.exception("Не удалось обработать письмо %s", message_id)
            result.failed += 1
            result.failed_ids.append(message_id)
    return result
