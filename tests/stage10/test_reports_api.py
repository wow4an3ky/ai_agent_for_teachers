from app.api.integrations import get_gmail_client
from app.api.sandbox import get_sandbox_runner
from app.core.config import get_settings
from app.main import app
from tests.stage5.helpers import FakeGmail
from tests.stage7.helpers import SOLUTION, TESTS_SRC, FakeRunner


def env(monkeypatch, tmp_path, **extra):
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path))
    for key, value in extra.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()


def build_case(client):
    g = client.post("/groups", json={"name": "ИВТ-22"}).json()
    for name, email in (("Иван Иванов", "ivan@example.com"), ("<script>alert(1)</script>", "evil@example.com"),
                        ("=HYPERLINK(\"http://x\")", "f@example.com")):
        client.post("/students", json={"full_name": name, "email": email, "group_ids": [g["id"]]})
    a = client.post("/assignments", json={"title": "Лаба <1>", "group_id": g["id"], "code": "LAB-01",
                                          "max_score": 50}).json()
    client.put(f"/assignments/{a['id']}/tests",
               files={"file": ("t.py", TESTS_SRC.encode(), "text/x-python")})
    gmail = FakeGmail()
    gmail.add("m1", "LAB-01 Иванов", {"lab1.py": SOLUTION}, "ivan@example.com")
    app.dependency_overrides[get_gmail_client] = lambda: gmail
    app.dependency_overrides[get_sandbox_runner] = lambda: FakeRunner()
    client.post("/integrations/gmail/sync")
    client.post("/integrations/gmail/process")
    sub = client.get("/submissions").json()[0]
    return g, a, sub


def test_grades_and_reports_end_to_end(client, monkeypatch, tmp_path):
    env(monkeypatch, tmp_path)
    try:
        g, a, sub = build_case(client)
        assert client.post(f"/submissions/{sub['id']}/run-tests").status_code == 200
        assert client.post("/grades/compute").json() == {"computed": 1, "unchanged": 0, "skipped": 0}
        assert client.post("/grades/compute").json()["unchanged"] == 1

        grade = client.get(f"/submissions/{sub['id']}/grade").json()
        assert grade["max_score"] == 50.0 and grade["final"]["score"] == 50.0
        assert grade["final"]["state"] == "auto" and len(grade["results"]) == 1

        bad = client.put(f"/submissions/{sub['id']}/grade", json={"decision": "override", "score": 51})
        assert bad.status_code == 422
        ok = client.put(f"/submissions/{sub['id']}/grade",
                        json={"decision": "override", "score": 40, "comment": "штраф за оформление"})
        assert ok.status_code == 200 and ok.json()["final"] == {
            "score": 40.0, "source": "teacher", "state": "overridden", "stale_auto": False}
        assert client.put("/submissions/9999/grade", json={"decision": "reject"}).status_code == 404

        book = client.get(f"/assignments/{a['id']}/gradebook").json()
        by_name = {r["full_name"]: r for r in book["rows"]}
        ivan = by_name["Иван Иванов"]
        assert (ivan["final_score"], ivan["auto_score"], ivan["grade_state"]) == (40.0, 50.0, "overridden")
        assert by_name["<script>alert(1)</script>"]["status_label"] == "нет сдачи"
        assert book["summary"]["students"] == 3 and book["summary"]["submitted"] == 1

        csv = client.get(f"/assignments/{a['id']}/gradebook.csv")
        assert csv.headers["content-type"].startswith("text/csv")
        assert csv.content.startswith(b"\xef\xbb\xbf")  # BOM для Excel
        text = csv.content.decode("utf-8-sig")
        assert text.startswith("Студент;Email;Попыток") and "Иван Иванов;ivan@example.com;1" in text
        assert "'=HYPERLINK" in text  # формула обезврежена

        html = client.get(f"/reports/assignments/{a['id']}")
        assert html.status_code == 200 and "default-src 'none'" in html.headers["content-security-policy"]
        assert "&lt;script&gt;" in html.text and "<script>alert" not in html.text
        assert "Лаба &lt;1&gt;" in html.text and "Иван Иванов" in html.text

        index = client.get("/reports")
        assert index.status_code == 200 and f"/reports/assignments/{a['id']}" in index.text
        assert client.get("/reports/review").status_code == 200
        assert "Нет работ" in client.get("/reports/review").text
        assert client.get("/assignments/9999/gradebook").status_code == 404
        assert client.get("/reports/assignments/9999").status_code == 404
    finally:
        get_settings.cache_clear()


def test_approve_requires_auto_score(client, monkeypatch, tmp_path):
    env(monkeypatch, tmp_path)
    try:
        g, a, sub = build_case(client)
        r = client.put(f"/submissions/{sub['id']}/grade", json={"decision": "approve"})
        assert r.status_code == 422
        client.post(f"/submissions/{sub['id']}/run-tests")
        client.post("/grades/compute")
        r = client.put(f"/submissions/{sub['id']}/grade", json={"decision": "approve", "comment": "ок"})
        assert r.json()["final"]["state"] == "approved"
    finally:
        get_settings.cache_clear()


def test_retention_endpoint(client, monkeypatch, tmp_path):
    env(monkeypatch, tmp_path)
    try:
        build_case(client)
        assert client.post("/admin/retention/run").status_code == 422  # срок обязателен
        assert client.post("/admin/retention/run", params={"older_than_days": 5}).status_code == 422
        r = client.post("/admin/retention/run", params={"older_than_days": 30})
        assert r.status_code == 200 and r.json()["dry_run"] is True
        assert r.json()["submissions"] in (0, 1)  # зависит от даты письма в тесте
    finally:
        get_settings.cache_clear()


def test_basic_auth_protects_everything_except_health(client, monkeypatch, tmp_path):
    env(monkeypatch, tmp_path, ADMIN_PASSWORD="s3cret", ADMIN_USER="teacher")
    try:
        assert client.get("/health").status_code == 200
        for path in ("/groups", "/docs", "/reports", "/openapi.json"):
            r = client.get(path)
            assert r.status_code == 401, path
            assert r.headers["www-authenticate"].startswith("Basic")
        assert client.get("/groups", auth=("teacher", "wrong")).status_code == 401
        assert client.get("/groups", auth=("admin", "s3cret")).status_code == 401
        assert client.get("/groups", auth=("teacher", "s3cret")).status_code == 200
        assert client.get("/reports", auth=("teacher", "s3cret")).status_code == 200
    finally:
        get_settings.cache_clear()


def test_auth_is_off_when_password_is_empty(client, monkeypatch, tmp_path):
    env(monkeypatch, tmp_path, ADMIN_PASSWORD="")
    try:
        assert client.get("/groups").status_code == 200
    finally:
        get_settings.cache_clear()
