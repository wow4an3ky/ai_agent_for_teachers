"""Сборка рабочей папки с файлами студента для запуска тестов.

Ничего не исполняется. Из архива берутся только безопасные файлы: имена проверяются,
размеры и число файлов ограничены, пути вида ../ и абсолютные отбрасываются.
"""

import io
import json
import os
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

CODE_EXT = {".py"}
DATA_EXT = {".txt", ".csv", ".json", ".dat", ".md", ".yaml", ".yml"}
# Файлы, которыми студент мог бы подменить настройки pytest или Python
RESERVED = {"conftest.py", "pytest.ini", "tox.ini", "setup.cfg", "pyproject.toml",
            "sitecustomize.py", "usercustomize.py", "pytest.py"}
SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv", ".idea", ".vscode",
             "_pytest", ".pytest_cache"}

MAX_FILES = 200
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_TOTAL_BYTES = 20 * 1024 * 1024
MAX_RATIO = 200


@dataclass
class Workspace:
    files: dict[str, bytes] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    @property
    def has_python(self) -> bool:
        return any(name.endswith(".py") for name in self.files)

    @property
    def total_bytes(self) -> int:
        return sum(len(v) for v in self.files.values())


def safe_relpath(name: str) -> str | None:
    """Нормализует путь внутри архива; None, если путь небезопасен."""
    name = name.replace("\\", "/")
    if not name or name.startswith("/") or ":" in name.split("/")[0]:
        return None
    parts = PurePosixPath(name).parts
    if any(p in ("..", "") for p in parts) or any(p in SKIP_DIRS for p in parts[:-1]):
        return None
    return "/".join(parts)


def notebook_to_python(data: bytes) -> str | None:
    try:
        nb = json.loads(data.decode("utf-8", "replace"))
        cells = nb["cells"]
    except (ValueError, KeyError, TypeError):
        return None
    out = []
    for cell in cells:
        if not isinstance(cell, dict) or cell.get("cell_type") != "code":
            continue
        source = cell.get("source", "")
        source = "".join(source) if isinstance(source, list) else str(source)
        lines = [("# " + ln) if ln.lstrip().startswith(("%", "!")) else ln
                 for ln in source.splitlines()]
        out.append("\n".join(lines))
    return "\n\n".join(out) + "\n"


def _allowed(name: str) -> bool:
    base = PurePosixPath(name).name.lower()
    ext = PurePosixPath(name).suffix.lower()
    return base not in RESERVED and (ext in CODE_EXT or ext in DATA_EXT)


def _add(ws: Workspace, name: str, data: bytes) -> None:
    if len(ws.files) >= MAX_FILES:
        ws.notes.append(f"skipped:{name}:too_many_files")
    elif ws.total_bytes + len(data) > MAX_TOTAL_BYTES:
        ws.notes.append(f"skipped:{name}:total_limit")
    else:
        ws.files[name] = data


def _add_zip(ws: Workspace, data: bytes) -> None:
    entries: list[tuple[str, bytes]] = []
    total = 0
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for info in z.infolist()[:2000]:
            if info.is_dir():
                continue
            rel = safe_relpath(info.filename)
            if rel is None:
                ws.notes.append(f"skipped:{info.filename[:100]}:unsafe_path")
                continue
            if not _allowed(rel):
                continue
            if info.flag_bits & 0x1:
                ws.notes.append(f"skipped:{rel}:encrypted")
                continue
            if info.file_size > MAX_FILE_BYTES or (
                info.file_size / max(info.compress_size, 1) > MAX_RATIO
            ):
                ws.notes.append(f"skipped:{rel}:too_large")
                continue
            with z.open(info) as f:
                raw = f.read(MAX_FILE_BYTES + 1)
            if len(raw) > MAX_FILE_BYTES or total + len(raw) > MAX_TOTAL_BYTES:
                ws.notes.append(f"skipped:{rel}:too_large")
                continue
            total += len(raw)
            entries.append((rel, raw))

    # Если все файлы лежат в одной общей папке (project/lab1.py), убираем её
    firsts = {PurePosixPath(n).parts[0] for n, _ in entries}
    if len(firsts) == 1 and all(len(PurePosixPath(n).parts) > 1 for n, _ in entries):
        entries = [("/".join(PurePosixPath(n).parts[1:]), raw) for n, raw in entries]
        entries = [(n, raw) for n, raw in entries if _allowed(n)]
    for name, raw in entries:
        _add(ws, name, raw)


def build_workspace(attachments: list[tuple[str, bytes]]) -> Workspace:
    """attachments: список (имя файла, содержимое)."""
    ws = Workspace()
    for filename, data in attachments:
        name = PurePosixPath(filename.replace("\\", "/")).name
        ext = PurePosixPath(name).suffix.lower()
        try:
            if ext == ".zip":
                _add_zip(ws, data)
            elif ext == ".ipynb":
                code = notebook_to_python(data)
                if code is not None:
                    _add(ws, PurePosixPath(name).stem + ".py", code.encode("utf-8"))
            elif _allowed(name):
                _add(ws, name, data)
        except zipfile.BadZipFile:
            ws.notes.append(f"skipped:{name[:100]}:bad_zip")
    return ws


def materialize(ws: Workspace, directory: Path) -> None:
    """Записывает файлы на диск. Права 755/644, чтобы их мог читать пользователь в контейнере."""
    directory.mkdir(parents=True, exist_ok=True)
    os.chmod(directory, 0o755)
    root = directory.resolve()
    for name, data in ws.files.items():
        target = (directory / name).resolve()
        if root not in target.parents:  # защита от выхода за пределы папки
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        current = target.parent
        while True:
            try:
                os.chmod(current, 0o755)
            except OSError:
                pass
            if current == root:
                break
            current = current.parent
        target.write_bytes(data)
        os.chmod(target, 0o644)
