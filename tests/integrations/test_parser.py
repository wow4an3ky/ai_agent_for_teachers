import base64
from datetime import UTC, datetime
from email.header import Header

from app.integrations.gmail.parser import parse_message


def b64(s: str) -> str:
    return base64.urlsafe_b64encode(s.encode()).decode().rstrip("=")


def make_raw(msg_id="m1", from_="Иван <ivan@example.com>", auth=None, subject="Лабораторная 1"):
    headers = [
        {"name": "From", "value": from_},
        {"name": "Subject", "value": Header(subject, "utf-8").encode()},
        {"name": "Message-ID", "value": f"<{msg_id}@mail.example.com>"},
        {"name": "Reply-To", "value": "Other <other@example.com>"},
    ]
    for a in auth or []:
        headers.append({"name": "Authentication-Results", "value": a})
    return {
        "id": msg_id,
        "threadId": "t1",
        "internalDate": "1795000000000",
        "payload": {
            "mimeType": "multipart/mixed",
            "headers": headers,
            "parts": [
                {"mimeType": "text/plain", "filename": "", "body": {"size": 6, "data": b64("Привет")}},
                {"mimeType": "text/x-python", "filename": "lab1.py",
                 "body": {"attachmentId": "att1", "size": 120}},
            ],
        },
    }


def test_parse_basic_fields():
    p = parse_message(make_raw(auth=["mx.google.com; dmarc=pass header.from=example.com"]))
    assert p.external_message_id == "m1"
    assert p.sender == "ivan@example.com"
    assert p.sender_name == "Иван"
    assert p.reply_to == "other@example.com"
    assert p.subject == "Лабораторная 1"
    assert p.rfc_message_id == "<m1@mail.example.com>"
    assert p.received_at == datetime.fromtimestamp(1795000000, tz=UTC)
    assert p.body_text == "Привет"
    assert len(p.auth_headers) == 1


def test_parse_attachments_including_nested():
    raw = make_raw()
    raw["payload"]["parts"] = [
        {"mimeType": "multipart/mixed", "filename": "", "body": {}, "parts": [
            {"mimeType": "application/pdf", "filename": "report.pdf",
             "body": {"attachmentId": "a2", "size": 5000}},
        ]},
    ]
    p = parse_message(raw)
    assert [(a.filename, a.attachment_id, a.size) for a in p.attachments] == [("report.pdf", "a2", 5000)]


def test_parse_message_without_optional_headers():
    raw = {"id": "m2", "internalDate": "1795000000000",
           "payload": {"mimeType": "text/plain", "headers": [{"name": "From", "value": "a@b.co"}],
                       "body": {"data": b64("текст")}}}
    p = parse_message(raw)
    assert p.sender == "a@b.co"
    assert p.subject is None and p.reply_to is None and p.rfc_message_id is None
    assert p.body_text == "текст" and p.attachments == []
