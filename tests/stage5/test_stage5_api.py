from app.api.integrations import get_gmail_client
from app.core.config import get_settings
from app.main import app
from tests.stage5.helpers import FakeGmail


def make_group(client, name="ИВТ-22"):
    return client.post("/groups", json={"name": name}).json()


def test_assignment_code_is_normalized_and_unique_per_group(client):
    g1, g2 = make_group(client, "A"), make_group(client, "B")
    r = client.post("/assignments", json={"title": "1", "group_id": g1["id"], "code": "lab 01"})
    assert r.status_code == 201 and r.json()["code"] == "LAB-01"
    dup = client.post("/assignments", json={"title": "2", "group_id": g1["id"], "code": "LAB_01"})
    assert dup.status_code == 409
    other = client.post("/assignments", json={"title": "3", "group_id": g2["id"], "code": "LAB-01"})
    assert other.status_code == 201


def test_patch_code_to_existing_code_conflicts(client):
    g = make_group(client)
    client.post("/assignments", json={"title": "1", "group_id": g["id"], "code": "LAB-01"})
    b = client.post("/assignments", json={"title": "2", "group_id": g["id"], "code": "LAB-02"}).json()
    assert client.patch(f"/assignments/{b['id']}", json={"code": "lab-01"}).status_code == 409
    assert client.patch(f"/assignments/{b['id']}", json={"code": "lab-03"}).json()["code"] == "LAB-03"


def test_sync_process_and_list_submissions_end_to_end(client, monkeypatch, tmp_path):
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path))
    get_settings.cache_clear()
    try:
        g = make_group(client)
        client.post("/students", json={"full_name": "Иван Иванов", "email": "ivan@example.com",
                                       "group_ids": [g["id"]]})
        a = client.post("/assignments", json={"title": "Лаба", "group_id": g["id"],
                                              "code": "LAB-01"}).json()
        gmail = FakeGmail()
        gmail.add("m1", subject="LAB-01 Иванов")
        gmail.add("m2", subject="Без кода")
        gmail.add("m3", subject="LAB-01 Чужой", sender="stranger@other.org",
                  auth="mx.google.com; dmarc=pass header.from=other.org")
        app.dependency_overrides[get_gmail_client] = lambda: gmail

        assert client.post("/integrations/gmail/sync").json()["created"] == 3
        r = client.post("/integrations/gmail/process")
        assert r.status_code == 200
        body = r.json()
        assert (body["processed"], body["unknown_sender"], body["failed"]) == (2, 1, 0)
        assert body["by_status"] == {"registered": 1, "needs_assignment": 1}

        # повторная обработка ничего не делает
        assert client.post("/integrations/gmail/process").json()["processed"] == 0

        listed = client.get("/submissions", params={"assignment_id": a["id"]}).json()
        assert len(listed) == 1
        s = listed[0]
        assert (s["status"], s["attempt_no"], s["is_counted"]) == ("registered", 1, True)
        assert s["attachments"][0]["filename"] == "lab1.py"
        assert client.get(f"/submissions/{s['id']}").json()["id"] == s["id"]
        assert client.get("/submissions", params={"status": "needs_assignment"}).json()[0][
            "assignment_id"] is None
        assert client.get("/submissions/9999").status_code == 404
    finally:
        get_settings.cache_clear()
