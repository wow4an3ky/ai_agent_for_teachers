from app.api.integrations import get_gmail_client
from app.api.sandbox import get_sandbox_runner
from app.core.config import get_settings
from app.main import app
from tests.stage5.helpers import FakeGmail
from tests.stage7.helpers import SOLUTION, TESTS_SRC, FakeRunner


def upload(client, assignment_id, name="test_lab01.py", content=TESTS_SRC.encode()):
    return client.put(f"/assignments/{assignment_id}/tests",
                      files={"file": (name, content, "text/x-python")})


def test_upload_tests_validation(client, monkeypatch, tmp_path):
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path))
    get_settings.cache_clear()
    try:
        g = client.post("/groups", json={"name": "A"}).json()
        a = client.post("/assignments", json={"title": "L", "group_id": g["id"]}).json()
        ok = upload(client, a["id"])
        assert ok.status_code == 200 and len(ok.json()["tests_sha256"]) == 64
        assert upload(client, a["id"], name="tests.txt").status_code == 422
        assert upload(client, a["id"], content=b"def test_x(:").status_code == 422
        assert upload(client, a["id"], content=b"x = 1\n").status_code == 422
        assert upload(client, 9999).status_code == 404
        # неудачная загрузка не затирает прежние тесты
        assert client.get(f"/assignments/{a['id']}").json()["tests_sha256"] == ok.json()["tests_sha256"]
    finally:
        get_settings.cache_clear()


def test_run_tests_end_to_end_with_fake_runner(client, monkeypatch, tmp_path):
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path))
    get_settings.cache_clear()
    try:
        g = client.post("/groups", json={"name": "ИВТ-22"}).json()
        client.post("/students", json={"full_name": "Иван", "email": "ivan@example.com",
                                       "group_ids": [g["id"]]})
        a = client.post("/assignments", json={"title": "Лаба", "group_id": g["id"],
                                              "code": "LAB-01"}).json()
        gmail = FakeGmail()
        gmail.add("m1", files={"lab1.py": SOLUTION})
        runner = FakeRunner()
        app.dependency_overrides[get_gmail_client] = lambda: gmail
        app.dependency_overrides[get_sandbox_runner] = lambda: runner

        client.post("/integrations/gmail/sync")
        client.post("/integrations/gmail/process")
        sub = client.get("/submissions").json()[0]

        # тестов ещё нет
        assert client.post(f"/submissions/{sub['id']}/run-tests").status_code == 409
        assert upload(client, a["id"]).status_code == 200

        r = client.post(f"/submissions/{sub['id']}/run-tests")
        assert r.status_code == 200
        body = r.json()
        assert (body["status"], body["passed"], body["total"]) == ("passed", 1, 1)
        assert body["tests_sha256"] and runner.calls[0]["files"] == ["lab1.py"]

        runs = client.get(f"/submissions/{sub['id']}/runs").json()
        assert len(runs) == 1 and runs[0]["id"] == body["id"]

        # пакетный запуск: этой сдаче тесты уже запускались
        assert client.post("/sandbox/run-pending").json()["total"] == 0
        assert client.post("/submissions/9999/run-tests").status_code == 404
        assert client.get("/submissions/9999/runs").status_code == 404
    finally:
        get_settings.cache_clear()


def test_run_pending_endpoint(client, monkeypatch, tmp_path):
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path))
    get_settings.cache_clear()
    try:
        g = client.post("/groups", json={"name": "ИВТ-22"}).json()
        client.post("/students", json={"full_name": "Иван", "email": "ivan@example.com",
                                       "group_ids": [g["id"]]})
        a = client.post("/assignments", json={"title": "Лаба", "group_id": g["id"],
                                              "code": "LAB-01"}).json()
        upload(client, a["id"])
        gmail = FakeGmail()
        gmail.add("m1", files={"lab1.py": SOLUTION})
        app.dependency_overrides[get_gmail_client] = lambda: gmail
        app.dependency_overrides[get_sandbox_runner] = lambda: FakeRunner()
        client.post("/integrations/gmail/sync")
        client.post("/integrations/gmail/process")
        out = client.post("/sandbox/run-pending").json()
        assert out == {"total": 1, "by_status": {"passed": 1}, "failed_submission_ids": []}
    finally:
        get_settings.cache_clear()


def test_sandbox_health_endpoint(client):
    app.dependency_overrides[get_sandbox_runner] = lambda: FakeRunner()
    r = client.get("/sandbox/health")
    assert r.status_code == 200 and r.json()["docker_available"] is True
