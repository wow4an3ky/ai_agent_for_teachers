import base64
from datetime import UTC, datetime
from types import SimpleNamespace

from app.database.models import Assignment, Email, Enrollment, Group, Student
from app.database.models.enums import (
    CountedAttemptPolicy,
    EmailAuthStatus,
    EmailProcessingStatus,
    LatePolicy,
)

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
GOOD_AUTH = "mx.google.com; dmarc=pass header.from=example.com"


def b64(s: str) -> str:
    return base64.urlsafe_b64encode(s.encode()).decode().rstrip("=")


class FakeGmail:
    """Подмена Gmail: хранит письма и вложения в памяти."""

    def __init__(self):
        self.raw: dict[str, dict] = {}
        self.files: dict[str, bytes] = {}
        self.broken_attachment_ids: set[str] = set()

    def add(self, msg_id, subject="LAB-01 Иванов", files=None, sender="ivan@example.com",
            auth=GOOD_AUTH):
        files = {"lab1.py": b"print('hi')"} if files is None else files
        parts = [{"mimeType": "text/plain", "filename": "", "body": {"size": 2, "data": b64("hi")}}]
        for i, (name, data) in enumerate(files.items()):
            att_id = f"{msg_id}-{i}"
            self.files[att_id] = data
            parts.append({"mimeType": "application/octet-stream", "filename": name,
                          "body": {"attachmentId": att_id, "size": len(data)}})
        headers = [{"name": "From", "value": sender}, {"name": "Subject", "value": subject}]
        if auth:
            headers.append({"name": "Authentication-Results", "value": auth})
        self.raw[msg_id] = {"id": msg_id, "internalDate": "1795000000000",
                            "payload": {"mimeType": "multipart/mixed", "headers": headers,
                                        "parts": parts}}

    # --- интерфейс GmailClient
    def list_message_ids(self, query, max_results):
        return list(self.raw)[:max_results]

    def get_message(self, message_id):
        return self.raw[message_id]

    def get_attachment(self, message_id, attachment_id):
        if attachment_id in self.broken_attachment_ids:
            raise RuntimeError("download failed")
        return self.files[attachment_id]


def make_world(session, *, deadline=None, grace=0, late_policy=LatePolicy.ACCEPT_FLAG,
               counted=CountedAttemptPolicy.LAST_ON_TIME, email="ivan@example.com", code="LAB-01"):
    group = Group(name="ИВТ-22")
    student = Student(full_name="Иван Иванов", email=email)
    session.add_all([group, student])
    session.flush()
    session.add(Enrollment(student_id=student.id, group_id=group.id))
    assignment = Assignment(code=code, title="Лабораторная 1", group_id=group.id,
                            deadline_utc=deadline, grace_minutes=grace,
                            late_policy=late_policy, counted_attempt_policy=counted)
    session.add(assignment)
    session.commit()
    return SimpleNamespace(group=group, student=student, assignment=assignment)


def add_email(session, msg_id, *, sender="ivan@example.com", subject="LAB-01 Иванов",
              received_at=NOW, auth=EmailAuthStatus.VERIFIED):
    e = Email(provider="gmail", external_message_id=msg_id, sender=sender, subject=subject,
              received_at=received_at, auth_status=auth,
              processing_status=EmailProcessingStatus.PENDING)
    session.add(e)
    session.commit()
    return e
