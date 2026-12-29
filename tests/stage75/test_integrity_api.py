from app.api.integrations import get_gmail_client
from app.core.config import get_settings
from app.main import app
from tests.stage5.helpers import FakeGmail
from tests.stage75.samples import ORIGINAL, RENAMED, STARTER


def setup_case(client, tmp_path, monkeypatch, enabled=True):
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path))
    monkeypatch.setenv("INTEGRITY_HIGH_LEVELS_ENABLED", "true" if enabled else "false")
    get_settings.cache_clear()
    g = client.post("/groups", json={"name": "ИВТ-22"}).json()
    for name, email in (("Иван", "ivan@example.com"), ("Пётр", "petr@example.com")):
        client.post("/students", json={"full_name": name, "email": email, "group_ids": [g["id"]]})
    a = client.post("/assignments", json={"title": "Лаба", "group_id": g["id"],
                                          "code": "LAB-01"}).json()
    gmail = FakeGmail()
    gmail.add("m1", "LAB-01 Иванов", {"lab1.py": ORIGINAL.encode()}, "ivan@example.com")
    gmail.add("m2", "LAB-01 Петров", {"lab1.py": RENAMED.encode()}, "petr@example.com")
    app.dependency_overrides[get_gmail_client] = lambda: gmail
    client.post("/integrations/gmail/sync")
    client.post("/integrations/gmail/process")
    subs = {s["student_id"]: s for s in client.get("/submissions").json()}
    return a, sorted(subs.values(), key=lambda s: s["id"])


def test_full_integrity_workflow(client, monkeypatch, tmp_path):
    try:
        a, (s1, s2) = setup_case(client, tmp_path, monkeypatch)
        out = client.post("/integrity/analyze").json()
        assert out["analyzed"] == 2 and out["failed_submission_ids"] == []
        assert client.post("/integrity/analyze").json()["analyzed"] == 0

        report = client.get(f"/integrity/submissions/{s2['id']}").json()
        peer = [s for s in report["signals"] if s["signal_type"] == "peer_similarity_code"][0]
        assert peer["level"] == "high" and report["levels_capped"] is False
        assert peer["evidence_json"]["other_submission_id"] == s1["id"]
        assert peer["limitations"] and peer["explanation"]
        assert len(report["similarity_findings"]) == 1
        assert report["review"]["status"] == "pending"

        pending = client.get("/integrity/reviews").json()
        assert len(pending) == 2 and all(r["max_level"] == "high" for r in pending)

        r = client.post(f"/integrity/submissions/{s2['id']}/review",
                        json={"status": "dismissed", "comment": "Общий источник",
                              "decided_by": "Преподаватель"})
        assert r.status_code == 200 and r.json()["decided_at"]
        assert client.post(f"/integrity/submissions/{s2['id']}/review",
                           json={"status": "pending"}).status_code == 422
        assert len(client.get("/integrity/reviews").json()) == 1
        assert client.get("/integrity/reviews", params={"status": "dismissed"}).json()[0][
            "comment"] == "Общий источник"

        summary = client.get(f"/integrity/assignments/{a['id']}/similarity").json()
        assert summary["pairs_total"] == 1 and summary["max_score"] >= 0.95
        assert summary["thresholds"]["high"] == 0.8 and summary["pairs"][0]["method"] == "ast_winnowing"
    finally:
        get_settings.cache_clear()


def test_levels_are_capped_by_default(client, monkeypatch, tmp_path):
    try:
        a, (s1, s2) = setup_case(client, tmp_path, monkeypatch, enabled=False)
        client.post("/integrity/analyze")
        report = client.get(f"/integrity/submissions/{s2['id']}").json()
        peer = [s for s in report["signals"] if s["signal_type"] == "peer_similarity_code"][0]
        assert peer["level"] == "low" and report["levels_capped"] is True
        assert peer["evidence_json"]["uncapped_level"] == "high"
        assert client.get("/integrity/reviews").json() == []
    finally:
        get_settings.cache_clear()


def test_starter_upload_and_reanalysis(client, monkeypatch, tmp_path):
    try:
        a, (s1, s2) = setup_case(client, tmp_path, monkeypatch)
        up = lambda name, data: client.put(  # noqa: E731
            f"/assignments/{a['id']}/starter", files={"file": (name, data, "text/plain")})
        assert up("starter.txt", b"x").status_code == 422
        assert up("starter.py", b"not python at all ((").status_code in (200, 422)
        assert up("starter.py", STARTER.encode()).json()["starter_code_path"].endswith("starter.py")
        assert client.put("/assignments/999/starter",
                          files={"file": ("s.py", b"x = 1", "text/plain")}).status_code == 404
        assert client.post("/integrity/analyze", params={"force": True}).json()["analyzed"] == 2
    finally:
        get_settings.cache_clear()


def test_oral_defense_flow(client, monkeypatch, tmp_path):
    try:
        a, (s1, s2) = setup_case(client, tmp_path, monkeypatch)
        oral = client.post(f"/integrity/submissions/{s1['id']}/oral-defense").json()
        assert 3 <= len(oral["questions_json"]) <= 5 and oral["outcome"] is None
        done = client.put(f"/integrity/oral-defense/{oral['id']}",
                          json={"outcome": "passed", "notes": "Уверенно объяснил"})
        assert done.status_code == 200 and done.json()["outcome"] == "passed"
        assert client.put(f"/integrity/oral-defense/{oral['id']}",
                          json={"outcome": "maybe"}).status_code == 422
        assert client.put("/integrity/oral-defense/999", json={"outcome": "failed"}).status_code == 404
        report = client.get(f"/integrity/submissions/{s1['id']}").json()
        assert report["oral_defense"][0]["outcome"] == "passed"
        assert client.post("/integrity/submissions/9999/oral-defense").status_code == 404
        assert client.get("/integrity/submissions/9999").status_code == 404
    finally:
        get_settings.cache_clear()
