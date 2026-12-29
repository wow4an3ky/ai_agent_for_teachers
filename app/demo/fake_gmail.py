"""Подмена Gmail для демонстрации: письма лежат в памяти, но проходят весь настоящий конвейер."""

import base64
from datetime import datetime


def _b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


def good_auth(domain: str) -> str:
    return f"mx.google.com; dmarc=pass header.from={domain}"


def failed_auth(domain: str) -> str:
    return (f"mx.google.com; spf=fail smtp.mailfrom={domain}; "
            f"dmarc=fail header.from={domain}")


class DemoGmail:
    def __init__(self) -> None:
        self.raw: dict[str, dict] = {}
        self.files: dict[str, bytes] = {}

    def add(self, msg_id: str, sender: str, subject: str, files: dict[str, str],
            received_at: datetime, auth: str) -> None:
        parts = [{"mimeType": "text/plain", "filename": "",
                  "body": {"size": 2, "data": _b64("hi")}}]
        for i, (name, content) in enumerate(files.items()):
            att_id = f"{msg_id}-{i}"
            self.files[att_id] = content.encode("utf-8")
            parts.append({"mimeType": "text/x-python", "filename": name,
                          "body": {"attachmentId": att_id, "size": len(self.files[att_id])}})
        self.raw[msg_id] = {
            "id": msg_id, "threadId": msg_id,
            "internalDate": str(int(received_at.timestamp() * 1000)),
            "payload": {"mimeType": "multipart/mixed", "parts": parts, "headers": [
                {"name": "From", "value": sender}, {"name": "Subject", "value": subject},
                {"name": "Message-ID", "value": f"<{msg_id}@demo.example>"},
                {"name": "Authentication-Results", "value": auth}]},
        }

    # --- тот же интерфейс, что у GmailClient
    def list_message_ids(self, query: str, max_results: int) -> list[str]:
        return list(self.raw)[:max_results]

    def get_message(self, message_id: str) -> dict:
        return self.raw[message_id]

    def get_attachment(self, message_id: str, attachment_id: str) -> bytes:
        return self.files[attachment_id]
