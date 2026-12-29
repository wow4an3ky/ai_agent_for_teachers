import zipfile

from app.services.extraction.extractors import MAX_TEXT_CHARS, extract
from tests.stage6.builders import make_docx, make_notebook, make_zip


# ---------- текст и кодировки
def test_python_file_utf8():
    r = extract("lab1.py", "print('привет')\n".encode("utf-8"))
    assert (r.kind, r.status) == ("text", "ok")
    assert "привет" in r.text and r.metadata["encoding"] == "utf-8"


def test_cp1251_file_from_windows():
    r = extract("report.txt", "Лабораторная работа".encode("cp1251"))
    assert r.status == "ok" and r.text == "Лабораторная работа"
    assert r.metadata["encoding"] == "cp1251"


def test_utf8_bom_and_crlf_are_normalized():
    r = extract("a.txt", b"\xef\xbb\xbfline1\r\nline2")
    assert r.text == "line1\nline2" and r.metadata["encoding"] == "utf-8-sig"


def test_empty_file_is_empty_status():
    assert extract("a.py", b"   \n").status == "empty"


def test_binary_unknown_file_is_unsupported():
    assert extract("data.bin", b"\x00\x01\x02\xff" * 10).status == "unsupported"


def test_unsupported_formats_have_hint():
    r = extract("old.doc", b"\xd0\xcf\x11\xe0")
    assert r.status == "unsupported" and "DOCX" in r.warnings[0]
    assert extract("scan.png", b"\x89PNG").status == "unsupported"


def test_long_text_is_truncated():
    r = extract("big.txt", ("a" * (MAX_TEXT_CHARS + 10)).encode())
    assert r.truncated and len(r.text) == MAX_TEXT_CHARS


# ---------- Jupyter
def test_notebook_text_and_execution_metadata():
    nb = make_notebook([("markdown", "# Заголовок", None), ("code", "x = 1", 1),
                        ("code", "print(x)", 2)])
    r = extract("lab.ipynb", nb)
    assert r.status == "ok" and r.kind == "ipynb"
    assert "# %% [code]\nx = 1" in r.text and "Заголовок" in r.text
    m = r.metadata
    assert (m["code_cells"], m["markdown_cells"], m["language"]) == (2, 1, "python")
    assert m["executed_in_order"] is True and m["execution_counts"] == [1, 2]


def test_notebook_executed_out_of_order_and_unexecuted():
    nb = make_notebook([("code", "a", 3), ("code", "b", 1), ("code", "c", None)])
    m = extract("lab.ipynb", nb).metadata
    assert m["executed_in_order"] is False
    assert m["unexecuted_code_cells"] == 1


def test_broken_notebook_is_error_without_exception():
    r = extract("lab.ipynb", b"{not json")
    assert r.status == "error" and r.error == "JSONDecodeError"
    assert extract("lab.ipynb", b'{"a": 1}').error == "not_a_notebook"


# ---------- DOCX
def test_docx_text_and_properties():
    r = extract("report.docx", make_docx(["Введение", "Вывод: всё работает"]))
    assert r.status == "ok" and r.kind == "docx"
    assert r.text == "Введение\nВывод: всё работает"
    m = r.metadata
    assert m["author"] == "Иван Иванов" and m["revision"] == 3
    assert m["total_editing_minutes"] == 42
    assert m["created"] == "2026-12-01T10:00:00Z"
    assert m["last_modified_by"] == "Иван Иванов"


def test_docx_detected_by_content_when_extension_is_wrong():
    r = extract("report.bin", make_docx(["Текст"]))
    assert r.kind == "docx" and r.text == "Текст"


def test_corrupt_docx_is_error():
    r = extract("report.docx", b"not a zip")
    assert r.status == "error" and r.error == "BadZipFile"


# ---------- ZIP
def test_zip_extracts_text_files_and_lists_skipped():
    z = make_zip({
        "src/main.py": "print('hi')".encode(),
        "README.md": "# Проект".encode(),
        "image.png": b"\x89PNG\x00",
        ".git/config": b"secret",
        "__pycache__/x.pyc": b"\x00",
    })
    r = extract("project.zip", z)
    assert r.status == "ok" and r.kind == "zip"
    assert "=== src/main.py ===\nprint('hi')" in r.text and "# Проект" in r.text
    assert r.metadata["entries_extracted"] == 2
    reasons = {s["name"]: s["reason"] for s in r.metadata["skipped"]}
    assert reasons["image.png"] == "not_text" and reasons[".git/config"] == "service_dir"


def test_zip_with_notebook_inside():
    z = make_zip({"lab.ipynb": make_notebook([("code", "x = 5", 1)])})
    assert "x = 5" in extract("p.zip", z).text


def test_zip_skips_too_large_and_suspicious_entries():
    z = make_zip({"big.txt": b"a" * (3 * 1024 * 1024), "ok.py": b"x = 1"})
    r = extract("p.zip", z)
    assert r.text.count("===") == 2  # только ok.py (открывающий и закрывающий маркер)
    reasons = {s["name"]: s["reason"] for s in r.metadata["skipped"]}
    assert reasons["big.txt"] == "too_large"


def test_zip_path_traversal_names_are_never_written_anywhere():
    z = make_zip({"../../evil.py": b"print('x')"})
    r = extract("p.zip", z)  # имя попадает только в текстовый маркер
    assert r.status == "ok" and "=== ../../evil.py ===" in r.text


def test_empty_zip_is_empty_status():
    assert extract("p.zip", make_zip({})).status == "empty"


def test_zip_detected_without_extension():
    r = extract("submission", make_zip({"a.py": b"x = 1"}))
    assert r.kind == "zip" and "x = 1" in r.text


def test_zip_marker_not_injectable_via_newline_in_name():
    z = zipfile.ZipInfo("a\n=== fake.py ===\n.py")
    import io
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(z, b"x = 1")
    r = extract("p.zip", buf.getvalue())
    assert "\n=== fake.py" not in r.text
