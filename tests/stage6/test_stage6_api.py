from app.api.integrations import get_gmail_client
from app.core.config import get_settings
from app.main import app
from tests.stage5.helpers import FakeGmail
from tests.stage6.builders import make_docx


def test_process_extracts_and_text_endpoints_work(client, monkeypatch, tmp_path):
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path))
    get_settings.cache_clear()
    try:
        g = client.post("/groups", json={"name": "ИВТ-22"}).json()
        client.post("/students", json={"full_name": "Иван", "email": "ivan@example.com",
                                       "group_ids": [g["id"]]})
        client.post("/assignments", json={"title": "Лаба", "group_id": g["id"], "code": "LAB-01"})
        gmail = FakeGmail()
        gmail.add("m1", files={"lab1.py": b"print('hi')", "report.docx": make_docx(["Вывод"]),
                               "pic.png": b"\x89PNG\x00"})
        app.dependency_overrides[get_gmail_client] = lambda: gmail

        client.post("/integrations/gmail/sync")
        r = client.post("/integrations/gmail/process").json()
        assert (r["processed"], r["extracted"]) == (1, 3)

        sub = client.get("/submissions").json()[0]
        kinds = {a["filename"]: a["file_metadata_json"]["kind"] for a in sub["attachments"]}
        assert kinds == {"lab1.py": "text", "report.docx": "docx", "pic.png": "unsupported"}

        ids = {a["filename"]: a["id"] for a in sub["attachments"]}
        text = client.get(f"/attachments/{ids['lab1.py']}/text").json()
        assert text["text"] == "print('hi')" and text["chars"] == 11
        assert client.get(f"/attachments/{ids['report.docx']}/text").json()["text"] == "Вывод"
        short = client.get(f"/attachments/{ids['lab1.py']}/text", params={"max_chars": 5}).json()
        assert (short["text"], short["shown_chars"], short["chars"]) == ("print", 5, 11)

        assert client.get(f"/attachments/{ids['pic.png']}/text").status_code == 404
        assert client.get("/attachments/9999").status_code == 404
        assert client.get(f"/attachments/{ids['lab1.py']}").json()["file_metadata_json"]["status"] == "ok"

        again = client.post("/attachments/extract").json()
        assert again["total"] == 0
        forced = client.post("/attachments/extract", params={"force": True}).json()
        assert (forced["total"], forced["ok"], forced["unsupported"]) == (3, 2, 1)
    finally:
        get_settings.cache_clear()
