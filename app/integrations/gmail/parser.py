"""Разбор ответа Gmail API (format=full) в простые структуры. Чистые функции, без сети."""

import base64
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.header import decode_header, make_header
from email.utils import parseaddr


@dataclass
class AttachmentInfo:
    filename: str
    mime_type: str | None
    size: int
    attachment_id: str | None


@dataclass
class ParsedEmail:
    external_message_id: str
    thread_id: str | None
    rfc_message_id: str | None
    sender: str
    sender_name: str | None
    reply_to: str | None
    subject: str | None
    received_at: datetime
    auth_headers: list[str] = field(default_factory=list)
    body_text: str = ""
    attachments: list[AttachmentInfo] = field(default_factory=list)


def _decode_header_value(value: str | None) -> str | None:
    if value is None:
        return None
    try:
        return str(make_header(decode_header(value))).strip()
    except Exception:
        return value.strip()


def _header_values(headers: list[dict], name: str) -> list[str]:
    return [h["value"] for h in headers if h.get("name", "").lower() == name.lower()]


def _first_header(headers: list[dict], name: str) -> str | None:
    values = _header_values(headers, name)
    return values[0] if values else None


def _walk(part: dict):
    yield part
    for sub in part.get("parts", []) or []:
        yield from _walk(sub)


def _decode_body(data: str) -> str:
    raw = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
    return raw.decode("utf-8", errors="replace")


def parse_message(raw: dict) -> ParsedEmail:
    payload = raw.get("payload", {})
    headers = payload.get("headers", [])

    from_header = _first_header(headers, "From") or ""
    name, addr = parseaddr(from_header)
    reply_name, reply_addr = parseaddr(_first_header(headers, "Reply-To") or "")

    body_text = ""
    attachments: list[AttachmentInfo] = []
    for part in _walk(payload):
        body = part.get("body", {}) or {}
        filename = part.get("filename") or ""
        if filename:
            attachments.append(
                AttachmentInfo(
                    filename=_decode_header_value(filename) or filename,
                    mime_type=part.get("mimeType"),
                    size=int(body.get("size", 0)),
                    attachment_id=body.get("attachmentId"),
                )
            )
        elif not body_text and part.get("mimeType") == "text/plain" and body.get("data"):
            body_text = _decode_body(body["data"])[:20000]

    return ParsedEmail(
        external_message_id=raw["id"],
        thread_id=raw.get("threadId"),
        rfc_message_id=_first_header(headers, "Message-ID"),
        sender=addr or from_header.strip(),
        sender_name=_decode_header_value(name) or None,
        reply_to=reply_addr or None,
        subject=_decode_header_value(_first_header(headers, "Subject")),
        received_at=datetime.fromtimestamp(int(raw["internalDate"]) / 1000, tz=UTC),
        auth_headers=_header_values(headers, "Authentication-Results"),
        body_text=body_text,
        attachments=attachments,
    )
