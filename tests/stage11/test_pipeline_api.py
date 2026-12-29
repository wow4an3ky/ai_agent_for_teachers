from app.api.pipeline import get_optional_gmail_client
from app.api.sandbox import get_sandbox_runner
from app.core.config import get_settings
from app.main import app
from tests.stage5.helpers import FakeGmail
from tests.stage7.helpers import SOLUTION, TESTS_SRC, FakeRunner


def test_pipeline_endpoints(client, monkeypatch, tmp_path):
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path))
    get_settings.cache_clear()
    try:
        g = client.post("/groups", json={"name": "ИВТ-22"}).json()
        client.post("/students", json={"full_name": "Иван", "email": "ivan@example.com",
                                       "group_ids": [g["id"]]})
        a = client.post("/assignments", json={"title": "Лаба", "group_id": g["id"],
                                              "code": "LAB-01"}).json()
        client.put(f"/assignments/{a['id']}/tests",
                   files={"file": ("t.py", TESTS_SRC.encode(), "text/x-python")})
        gmail = FakeGmail()
        gmail.add("m1", "LAB-01 Иванов", {"lab1.py": SOLUTION}, "ivan@example.com")
        app.dependency_overrides[get_optional_gmail_client] = lambda: gmail
        app.dependency_overrides[get_sandbox_runner] = lambda: FakeRunner()

        r = client.post("/pipeline/run")
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "ok" and body["run_id"]
        assert [s["name"] for s in body["steps"]][:2] == ["gmail_sync", "process_emails"]
        assert body["steps"][0]["counts"]["created"] == 1

        again = client.post("/pipeline/run").json()
        assert again["steps"][0]["counts"]["created"] == 0

        runs = client.get("/pipeline/runs").json()
        assert len(runs) == 2 and runs[0]["id"] > runs[1]["id"]
        assert runs[0]["trigger"] == "api" and runs[0]["status"] == "ok"
        assert runs[0]["steps"][0]["name"] == "gmail_sync"

        grade = client.get("/submissions/1/grade").json()
        assert grade["final"]["score"] == 100.0  # весь путь без ручных вызовов
    finally:
        get_settings.cache_clear()


def test_pipeline_without_gmail_skips_mail_steps(client, monkeypatch, tmp_path):
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path))
    get_settings.cache_clear()
    try:
        app.dependency_overrides[get_optional_gmail_client] = lambda: None
        app.dependency_overrides[get_sandbox_runner] = lambda: FakeRunner()
        body = client.post("/pipeline/run").json()
        skipped = [s["name"] for s in body["steps"] if s["skipped"]]
        assert skipped == ["gmail_sync", "process_emails"] and body["status"] == "ok"
    finally:
        get_settings.cache_clear()
