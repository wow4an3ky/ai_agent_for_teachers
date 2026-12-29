"""Извлечение текста и метаданных из файлов студентов.

Чистые функции без базы данных. Файлы нигде не исполняются и не распаковываются на диск:
архивы читаются только в памяти и с жёсткими лимитами.
"""

import codecs
import io
import json
import zipfile
from dataclasses import dataclass, field
from pathlib import PurePosixPath

try:  # защита от «бомб» в XML; если пакета нет — стандартный разбор
    from defusedxml.ElementTree import fromstring as xml_fromstring
except ImportError:  # pragma: no cover
    from xml.etree.ElementTree import fromstring as xml_fromstring

EXTRACTOR_VERSION = 1

MAX_TEXT_CHARS = 1_000_000
MAX_PDF_PAGES = 300
MAX_XML_BYTES = 30 * 1024 * 1024
MAX_ZIP_ENTRIES = 500
MAX_ZIP_TEXT_FILES = 100
MAX_ENTRY_BYTES = 2 * 1024 * 1024
MAX_ZIP_TOTAL_BYTES = 20 * 1024 * 1024
MAX_COMPRESSION_RATIO = 200
MAX_LISTED_SKIPS = 50

TEXT_EXT = {
    ".py", ".txt", ".md", ".rst", ".csv", ".tsv", ".json", ".yaml", ".yml", ".xml", ".html",
    ".css", ".js", ".ts", ".java", ".c", ".h", ".cpp", ".hpp", ".cc", ".cs", ".go", ".rs",
    ".kt", ".swift", ".php", ".rb", ".sql", ".sh", ".bat", ".ps1", ".r", ".m", ".tex",
    ".ini", ".cfg", ".toml", ".pas", ".asm",
}
UNSUPPORTED_EXT = {
    ".doc": "Старый формат DOC не поддерживается: попросите сохранить как DOCX или PDF",
    ".odt": "Формат ODT не поддерживается: попросите сохранить как DOCX или PDF",
    ".rtf": "Формат RTF не поддерживается: попросите сохранить как DOCX или PDF",
    ".xls": "Таблицы не поддерживаются", ".xlsx": "Таблицы не поддерживаются",
    ".ppt": "Презентации не поддерживаются", ".pptx": "Презентации не поддерживаются",
    ".png": "Изображения не поддерживаются (распознавание текста не реализовано)",
    ".jpg": "Изображения не поддерживаются (распознавание текста не реализовано)",
    ".jpeg": "Изображения не поддерживаются (распознавание текста не реализовано)",
    ".gif": "Изображения не поддерживаются", ".bmp": "Изображения не поддерживаются",
    ".rar": "Архивы RAR/7z не поддерживаются: нужен ZIP", ".7z": "Архивы RAR/7z не поддерживаются: нужен ZIP",
    ".exe": "Исполняемые файлы не обрабатываются", ".dll": "Исполняемые файлы не обрабатываются",
}
SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv", ".idea", ".vscode"}


@dataclass
class Extraction:
    kind: str
    status: str  # ok | empty | unsupported | error
    text: str = ""
    metadata: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    error: str | None = None
    truncated: bool = False

    def to_json(self) -> dict:
        return {
            "extractor_version": EXTRACTOR_VERSION,
            "kind": self.kind,
            "status": self.status,
            "text_chars": len(self.text),
            "truncated": self.truncated,
            "warnings": self.warnings,
            "error": self.error,
            "metadata": self.metadata,
        }


# ---------------------------------------------------------------- вспомогательное
def looks_binary(data: bytes) -> bool:
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return False
    return b"\x00" in data[:8192]


def decode_text(data: bytes) -> tuple[str, str]:
    """Определяет кодировку: UTF-8 (в т. ч. с BOM), UTF-16, иначе CP1251 (типично для Windows)."""
    if data.startswith(codecs.BOM_UTF8):
        return data[3:].decode("utf-8", "replace"), "utf-8-sig"
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return data.decode("utf-16", "replace"), "utf-16"
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return data.decode("cp1251", "replace"), "cp1251"


def _clean(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")


def _ext(name: str) -> str:
    return PurePosixPath(name.replace("\\", "/")).suffix.lower()


def _safe_name(name: str) -> str:
    return name.replace("\n", " ").replace("\r", " ")[:300]


# ---------------------------------------------------------------- текст и код
def extract_text_file(data: bytes) -> Extraction:
    if looks_binary(data):
        return Extraction("binary", "unsupported", warnings=["Файл похож на двоичный"])
    text, encoding = decode_text(data)
    text = _clean(text)
    meta = {"encoding": encoding, "lines": text.count("\n") + (1 if text else 0)}
    status = "ok" if text.strip() else "empty"
    return Extraction("text", status, text, meta)


# ---------------------------------------------------------------- Jupyter
def extract_notebook(data: bytes) -> Extraction:
    raw, _ = decode_text(data)
    nb = json.loads(raw)
    if not isinstance(nb, dict) or not isinstance(nb.get("cells"), list):
        return Extraction("ipynb", "error", error="not_a_notebook")

    parts: list[str] = []
    code_cells = md_cells = 0
    counts: list[int | None] = []
    error_cells = output_chars = 0
    for cell in nb["cells"]:
        if not isinstance(cell, dict):
            continue
        source = cell.get("source", "")
        source = "".join(source) if isinstance(source, list) else str(source)
        kind = cell.get("cell_type")
        if kind == "code":
            code_cells += 1
            counts.append(cell.get("execution_count"))
            parts.append("# %% [code]\n" + source)
            for out in cell.get("outputs", []) or []:
                if isinstance(out, dict):
                    if out.get("output_type") == "error":
                        error_cells += 1
                    text_out = out.get("text")
                    if isinstance(text_out, list):
                        output_chars += sum(len(s) for s in text_out)
                    elif isinstance(text_out, str):
                        output_chars += len(text_out)
        elif kind == "markdown":
            md_cells += 1
            parts.append("# %% [markdown]\n" + source)
        else:
            parts.append(f"# %% [{kind}]\n" + source)

    executed = [c for c in counts if isinstance(c, int)]
    info = nb.get("metadata", {}).get("language_info", {}) if isinstance(nb.get("metadata"), dict) else {}
    meta = {
        "nbformat": nb.get("nbformat"),
        "language": info.get("name") if isinstance(info, dict) else None,
        "cells": len(nb["cells"]),
        "code_cells": code_cells,
        "markdown_cells": md_cells,
        "executed_code_cells": len(executed),
        "unexecuted_code_cells": code_cells - len(executed),
        "execution_counts": executed[:200],
        "executed_in_order": executed == list(range(1, len(executed) + 1)),
        "cells_with_errors": error_cells,
        "output_chars": output_chars,
    }
    text = _clean("\n\n".join(parts))
    return Extraction("ipynb", "ok" if text.strip() else "empty", text, meta)


# ---------------------------------------------------------------- DOCX (без сторонних библиотек)
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_DC = "{http://purl.org/dc/elements/1.1/}"
_CP = "{http://schemas.openxmlformats.org/package/2006/metadata/core-properties}"
_DCT = "{http://purl.org/dc/terms/}"
_EP = "{http://schemas.openxmlformats.org/officeDocument/2006/extended-properties}"


def _read_member(z: zipfile.ZipFile, name: str) -> bytes | None:
    try:
        info = z.getinfo(name)
    except KeyError:
        return None
    if info.file_size > MAX_XML_BYTES:
        raise ValueError("xml_too_large")
    return z.read(info)


def _xml_text(root, tag: str) -> str | None:
    el = root.find(tag)
    return el.text.strip() if el is not None and el.text else None


def extract_docx(data: bytes) -> Extraction:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        body = _read_member(z, "word/document.xml")
        if body is None:
            return Extraction("docx", "error", error="no_document_xml")
        root = xml_fromstring(body)
        lines = []
        for p in root.iter(_W + "p"):
            parts = []
            for el in p.iter():
                if el.tag == _W + "t":
                    parts.append(el.text or "")
                elif el.tag == _W + "tab":
                    parts.append("\t")
                elif el.tag in (_W + "br", _W + "cr"):
                    parts.append("\n")
            lines.append("".join(parts))
        text = _clean("\n".join(lines)).strip()

        meta: dict = {"paragraphs": len(lines)}
        core = _read_member(z, "docProps/core.xml")
        if core:
            c = xml_fromstring(core)
            revision = _xml_text(c, _CP + "revision")
            meta.update(
                author=_xml_text(c, _DC + "creator"),
                last_modified_by=_xml_text(c, _CP + "lastModifiedBy"),
                created=_xml_text(c, _DCT + "created"),
                modified=_xml_text(c, _DCT + "modified"),
                revision=int(revision) if revision and revision.isdigit() else None,
            )
        app = _read_member(z, "docProps/app.xml")
        if app:
            a = xml_fromstring(app)
            total = _xml_text(a, _EP + "TotalTime")
            meta.update(
                application=_xml_text(a, _EP + "Application"),
                total_editing_minutes=int(total) if total and total.isdigit() else None,
            )
    return Extraction("docx", "ok" if text else "empty", text, meta)


# ---------------------------------------------------------------- PDF
def extract_pdf(data: bytes) -> Extraction:
    try:
        from pypdf import PdfReader
    except ImportError:
        return Extraction("pdf", "error", error="pypdf_not_installed")

    reader = PdfReader(io.BytesIO(data))
    warnings: list[str] = []
    if reader.is_encrypted:
        try:
            ok = reader.decrypt("")
        except Exception:
            ok = 0
        if not ok:
            return Extraction("pdf", "error", error="encrypted")
        warnings.append("PDF был зашифрован пустым паролем")

    meta: dict = {"pages": len(reader.pages)}
    try:
        info = reader.metadata
        if info is not None:
            meta.update(title=info.title, author=info.author, creator=info.creator,
                        producer=info.producer)
            for key, getter in (("created", lambda: info.creation_date),
                                ("modified", lambda: info.modification_date)):
                try:
                    value = getter()
                    meta[key] = value.isoformat() if value else None
                except Exception:
                    meta[key] = None
    except Exception:
        warnings.append("Не удалось прочитать метаданные PDF")

    chunks = []
    for i, page in enumerate(reader.pages[:MAX_PDF_PAGES], start=1):
        chunks.append(f"--- страница {i} ---\n" + (page.extract_text() or ""))
    if len(reader.pages) > MAX_PDF_PAGES:
        warnings.append(f"Прочитаны только первые {MAX_PDF_PAGES} страниц")
    text = _clean("\n".join(chunks))
    body = "".join(c.split("\n", 1)[1] if "\n" in c else "" for c in chunks).strip()
    if not body:
        warnings.append("Текста нет: возможно, это скан (распознавание текста не реализовано)")
        return Extraction("pdf", "empty", "", meta, warnings)
    return Extraction("pdf", "ok", text, meta, warnings)


# ---------------------------------------------------------------- ZIP
def extract_zip(data: bytes) -> Extraction:
    skipped: list[dict] = []
    parts: list[str] = []
    extracted = 0
    total_bytes = 0

    def skip(name: str, reason: str) -> None:
        if len(skipped) < MAX_LISTED_SKIPS:
            skipped.append({"name": _safe_name(name), "reason": reason})

    with zipfile.ZipFile(io.BytesIO(data)) as z:
        infos = z.infolist()
        entries_total = len(infos)
        warnings: list[str] = []
        if entries_total > MAX_ZIP_ENTRIES:
            warnings.append(f"В архиве {entries_total} записей, просмотрены первые {MAX_ZIP_ENTRIES}")
        for info in infos[:MAX_ZIP_ENTRIES]:
            name = info.filename
            if info.is_dir():
                continue
            segments = set(PurePosixPath(name.replace("\\", "/")).parts[:-1])
            if segments & SKIP_DIRS:
                skip(name, "service_dir")
                continue
            ext = _ext(name)
            if ext not in TEXT_EXT and ext != ".ipynb":
                skip(name, "not_text")
                continue
            if info.flag_bits & 0x1:
                skip(name, "encrypted")
                continue
            if info.file_size > MAX_ENTRY_BYTES:
                skip(name, "too_large")
                continue
            if info.file_size / max(info.compress_size, 1) > MAX_COMPRESSION_RATIO:
                skip(name, "suspicious_ratio")
                continue
            if extracted >= MAX_ZIP_TEXT_FILES:
                skip(name, "too_many_files")
                continue
            with z.open(info) as f:
                raw = f.read(MAX_ENTRY_BYTES + 1)
            if len(raw) > MAX_ENTRY_BYTES:
                skip(name, "too_large")
                continue
            if total_bytes + len(raw) > MAX_ZIP_TOTAL_BYTES:
                skip(name, "total_limit")
                continue
            total_bytes += len(raw)
            try:
                sub = extract_notebook(raw) if ext == ".ipynb" else extract_text_file(raw)
            except Exception:
                skip(name, "unreadable")
                continue
            if sub.status != "ok":
                skip(name, sub.status)
                continue
            parts.append(f"=== {_safe_name(name)} ===\n{sub.text}")
            extracted += 1

    meta = {
        "entries_total": entries_total,
        "entries_extracted": extracted,
        "skipped": skipped,
        "uncompressed_text_bytes": total_bytes,
    }
    text = "\n\n".join(parts)
    return Extraction("zip", "ok" if text.strip() else "empty", text, meta, warnings)


# ---------------------------------------------------------------- диспетчер
def _is_zip(data: bytes) -> bool:
    return data[:4] == b"PK\x03\x04"


def _zip_is_docx(data: bytes) -> bool:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            return "word/document.xml" in z.namelist()
    except zipfile.BadZipFile:
        return False


def _dispatch(filename: str, data: bytes) -> Extraction:
    ext = _ext(filename)
    if ext in UNSUPPORTED_EXT:
        return Extraction("unsupported", "unsupported", warnings=[UNSUPPORTED_EXT[ext]])
    if ext == ".pdf" or data[:5] == b"%PDF-":
        return extract_pdf(data)
    if ext == ".docx":
        return extract_docx(data)
    if ext == ".ipynb":
        return extract_notebook(data)
    if ext == ".zip":
        return extract_zip(data)
    if ext in TEXT_EXT:
        return extract_text_file(data)
    if _is_zip(data):
        return extract_docx(data) if _zip_is_docx(data) else extract_zip(data)
    if looks_binary(data):
        return Extraction("binary", "unsupported", warnings=["Неизвестный двоичный формат"])
    return extract_text_file(data)


def extract(filename: str, data: bytes) -> Extraction:
    """Главная функция. Никогда не бросает исключений: ошибки попадают в результат."""
    try:
        result = _dispatch(filename, data)
    except Exception as exc:
        # В сообщение попадает только тип ошибки: текст исключения может содержать данные файла.
        return Extraction(_ext(filename).lstrip(".") or "unknown", "error", error=type(exc).__name__)
    if len(result.text) > MAX_TEXT_CHARS:
        result.text = result.text[:MAX_TEXT_CHARS]
        result.truncated = True
        result.warnings.append(f"Текст обрезан до {MAX_TEXT_CHARS} символов")
    return result
