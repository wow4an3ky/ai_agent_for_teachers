from sqlalchemy import select

from app.database.models import Attachment
from app.services.extraction.pending import extract_pending
from app.services.submission_processing import process_pending
from tests.stage5.helpers import FakeGmail, add_email, make_world
from tests.stage6.builders import make_docx, make_notebook

FILES = {
    "lab1.py": "print('привет')".encode(),
    "report.docx": make_docx(["Введение", "Вывод"]),
    "lab.ipynb": make_notebook([("code", "x = 1", 1)]),
    "scan.png": b"\x89PNG\x00\x01",
}


def prepare(session, tmp_path, files=None):
    make_world(session)
    gmail = FakeGmail()
    gmail.add("m1", files=FILES if files is None else files)
    add_email(session, "m1")
    process_pending(session, gmail, tmp_path)


def by_name(session):
    return {a.filename: a for a in session.scalars(select(Attachment))}


def test_extract_pending_handles_all_types(session, tmp_path):
    prepare(session, tmp_path)
    summary = extract_pending(session, tmp_path)
    assert (summary.total, summary.ok, summary.unsupported, summary.error) == (4, 3, 1, 0)

    a = by_name(session)
    py = a["lab1.py"]
    assert py.extracted_text_path == f"extracted/{py.id}.txt"
    assert (tmp_path / py.extracted_text_path).read_text(encoding="utf-8") == "print('привет')"
    assert py.file_metadata_json["kind"] == "text" and py.file_metadata_json["status"] == "ok"

    docx = a["report.docx"].file_metadata_json
    assert docx["kind"] == "docx" and docx["metadata"]["author"] == "Иван Иванов"
    assert a["lab.ipynb"].file_metadata_json["metadata"]["executed_in_order"] is True

    png = a["scan.png"]
    assert png.extracted_text_path is None
    assert png.file_metadata_json["status"] == "unsupported"


def test_extract_pending_is_idempotent_and_force_repeats(session, tmp_path):
    prepare(session, tmp_path)
    assert extract_pending(session, tmp_path).total == 4
    assert extract_pending(session, tmp_path).total == 0
    assert extract_pending(session, tmp_path, force=True).total == 4


def test_missing_file_is_recorded_as_error(session, tmp_path):
    prepare(session, tmp_path, files={"lab1.py": b"x = 1"})
    att = session.scalar(select(Attachment))
    (tmp_path / att.storage_path).unlink()
    summary = extract_pending(session, tmp_path)
    assert summary.error == 1
    assert session.get(Attachment, att.id).file_metadata_json["error"] == "file_missing"


def test_extract_single_attachment_by_id(session, tmp_path):
    prepare(session, tmp_path)
    first = session.scalar(select(Attachment).order_by(Attachment.id))
    assert extract_pending(session, tmp_path, attachment_id=first.id).total == 1
    assert extract_pending(session, tmp_path).total == 3
