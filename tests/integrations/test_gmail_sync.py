from sqlalchemy import select

from app.api.integrations import get_gmail_client
from app.core.config import get_settings
from app.database.models import Email
from app.database.models.enums import EmailAuthStatus
from app.main import app
from app.services.gmail_sync import sync_gmail
from tests.integrations.test_parser import make_raw

GOOD_AUTH = ["mx.google.com; dmarc=pass header.from=example.com"]


class FakeClient:
    def __init__(self, messages: dict):
        self.messages = messages

    def list_message_ids(self, query, max_results):
        return list(self.messages)[:max_results]

    def get_message(self, message_id):
        m = self.messages[message_id]
        if isinstance(m, Exception):
            raise m
        return m


def test_sync_is_idempotent(session):
    client = FakeClient({"m1": make_raw("m1", auth=GOOD_AUTH), "m2": make_raw("m2")})
    first = sync_gmail(session, client, "in:inbox", 50)
    assert (first.created, first.skipped, first.failed) == (2, 0, 0)
    second = sync_gmail(session, client, "in:inbox", 50)
    assert (second.created, second.skipped, second.failed) == (0, 2, 0)
    assert len(session.scalars(select(Email)).all()) == 2


def test_sync_saves_fields_and_auth_status(session):
    sync_gmail(session, FakeClient({"m1": make_raw("m1", auth=GOOD_AUTH),
                                    "m2": make_raw("m2")}), "q", 50)
    e1 = session.scalar(select(Email).where(Email.external_message_id == "m1"))
    e2 = session.scalar(select(Email).where(Email.external_message_id == "m2"))
    assert e1.sender == "ivan@example.com" and e1.subject == "Лабораторная 1"
    assert e1.auth_status == EmailAuthStatus.VERIFIED
    assert e2.auth_status == EmailAuthStatus.UNKNOWN


def test_sync_one_broken_message_does_not_stop_others(session):
    client = FakeClient({"m1": make_raw("m1"), "bad": RuntimeError("boom"), "m3": make_raw("m3")})
    r = sync_gmail(session, client, "q", 50)
    assert (r.created, r.failed, r.failed_ids) == (2, 1, ["bad"])


def test_sync_endpoint_with_fake_client(client):
    app.dependency_overrides[get_gmail_client] = lambda: FakeClient({"m1": make_raw("m1")})
    r = client.post("/integrations/gmail/sync")
    assert r.status_code == 200
    assert r.json() == {"created": 1, "skipped": 0, "failed": 0, "failed_ids": []}
    again = client.post("/integrations/gmail/sync").json()
    assert (again["created"], again["skipped"]) == (0, 1)


def test_sync_endpoint_without_token_returns_503(client, monkeypatch, tmp_path):
    monkeypatch.setenv("GMAIL_TOKEN_FILE", str(tmp_path / "none.json"))
    get_settings.cache_clear()
    try:
        r = client.post("/integrations/gmail/sync")
    finally:
        get_settings.cache_clear()
    assert r.status_code == 503
    assert "gmail_auth.py" in r.json()["detail"]
