import pytest

pytest.importorskip("pypdf")

from app.services.extraction.extractors import extract  # noqa: E402
from tests.stage6.builders import make_pdf  # noqa: E402


def test_pdf_text_and_metadata():
    r = extract("report.pdf", make_pdf("Hello PDF"))
    assert (r.kind, r.status) == ("pdf", "ok")
    assert "Hello PDF" in r.text and r.metadata["pages"] == 1


def test_pdf_detected_by_content_without_extension():
    assert extract("submission", make_pdf("Hello PDF")).kind == "pdf"


def test_pdf_without_text_is_marked_as_possible_scan():
    r = extract("scan.pdf", make_pdf(""))
    assert r.status == "empty" and any("скан" in w for w in r.warnings)


def test_corrupt_pdf_is_error_not_exception():
    r = extract("broken.pdf", b"%PDF-1.4 this is not really a pdf")
    assert r.status in ("error", "empty")
