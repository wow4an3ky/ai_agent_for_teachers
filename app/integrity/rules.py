"""Правила-подсказки: артефакты генерации в комментариях, лишние библиотеки, метаданные файлов."""

import ast
import io
import sys
import tokenize
from datetime import UTC, datetime

from app.integrity.levels import Level
from app.integrity.signals import Signal

STRONG_PHRASES = (
    "as an ai", "as a language model", "i'm sorry", "i apologize", "i hope this helps",
    "here's the code", "here is the code", "here's the solution", "here is the solution",
    "let me know if", "chatgpt", "openai", "gpt-4", "gpt-3", "copilot",
    "как языковая модель", "как ии", "как искусственный интеллект", "вот код",
    "вот решение", "надеюсь, это поможет", "дайте знать, если",
)
STDLIB = set(getattr(sys, "stdlib_module_names", ()))
MAX_EVIDENCE_TEXT = 120


def _comments(source: str) -> list[tuple[int, str]]:
    found = []
    try:
        for tok in tokenize.generate_tokens(io.StringIO(source).readline):
            if tok.type == tokenize.COMMENT:
                found.append((tok.start[0], tok.string.lstrip("# ").strip()))
    except (tokenize.TokenError, IndentationError, SyntaxError):
        pass
    return found


def _docstrings(source: str) -> list[tuple[int, str]]:
    found = []
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError):
        return found
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            doc = ast.get_docstring(node)
            if doc:
                found.append((getattr(node, "lineno", 1), doc))
    return found


def generation_phrases(files: dict[str, str]) -> Signal | None:
    """Фразы, типичные для ответов чат-ботов, в комментариях и docstring."""
    hits = []
    for path, source in files.items():
        for line, text in _comments(source) + _docstrings(source):
            low = text.lower()
            for phrase in STRONG_PHRASES:
                if phrase in low:
                    hits.append({"file": path, "line": line, "phrase": phrase,
                                 "text": text[:MAX_EVIDENCE_TEXT]})
                    break
    if not hits:
        return None
    return Signal(
        signal_type="generation_phrases",
        level=Level.MEDIUM,
        score=float(len(hits)),
        explanation=(f"В комментариях найдены фразы, типичные для ответов чат-ботов "
                     f"({len(hits)} шт.), например: «{hits[0]['phrase']}»."),
        limitations=("Студент мог написать такую фразу сам или упомянуть инструмент в учебном "
                     "комментарии. Это подсказка для беседы, а не доказательство."),
        evidence={"hits": hits[:10]},
    )


def top_level_imports(files: dict[str, str]) -> dict[str, str]:
    """Модуль -> файл, где он импортируется."""
    found: dict[str, str] = {}
    for path, source in files.items():
        try:
            tree = ast.parse(source)
        except (SyntaxError, ValueError, RecursionError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    found.setdefault(alias.name.split(".")[0], path)
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                found.setdefault(node.module.split(".")[0], path)
    return found


def imports_outside_course(files: dict[str, str], allowed: list[str] | None,
                           local_modules: set[str] | None = None) -> Signal | None:
    """Модули не из списка разрешённых. Стандартная библиотека и свои файлы не считаются."""
    if not allowed:
        return None
    allowed_set = {a.split(".")[0] for a in allowed}
    local = {m.split(".")[0] for m in (local_modules or set())}
    extra = {m: p for m, p in top_level_imports(files).items()
             if m not in allowed_set and m not in STDLIB and m not in local}
    if not extra:
        return None
    return Signal(
        signal_type="imports_outside_course",
        level=Level.LOW,
        score=float(len(extra)),
        explanation="Используются библиотеки вне списка задания: " + ", ".join(sorted(extra)) + ".",
        limitations="Студент мог найти библиотеку сам и использовать её честно; проверьте условие.",
        evidence={"modules": [{"module": m, "file": p} for m, p in sorted(extra.items())]},
    )


# ---------------------------------------------------------------- метаданные файлов
def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def metadata_signals(attachments: list[dict], submitted_at: datetime) -> list[Signal]:
    """attachments: список file_metadata_json (с ключом filename)."""
    signals: list[Signal] = []
    if submitted_at.tzinfo is None:
        submitted_at = submitted_at.replace(tzinfo=UTC)
    for att in attachments:
        meta = att.get("metadata") or {}
        name = att.get("filename", "")
        chars = att.get("text_chars", 0) or 0
        if att.get("kind") == "docx" and att.get("status") == "ok" and chars >= 2000:
            minutes, revision = meta.get("total_editing_minutes"), meta.get("revision")
            if minutes is not None and minutes <= 2 and (revision is None or revision <= 1):
                signals.append(Signal(
                    signal_type="docx_short_editing_time",
                    level=Level.LOW,
                    score=float(minutes),
                    explanation=(f"Документ {name} объёмом {chars} знаков "
                                 f"редактировался не более {minutes} мин."),
                    limitations=("Текст мог быть написан в другом редакторе и вставлен "
                                 "или сохранён копией."),
                    evidence={"file": name, "editing_minutes": minutes, "revision": revision,
                              "chars": chars},
                ))
            created = _parse_dt(meta.get("created"))
            if created and 0 <= (submitted_at - created).total_seconds() <= 300:
                signals.append(Signal(
                    signal_type="docx_created_just_before_submission",
                    level=Level.INFO,
                    explanation=f"Документ {name} создан менее чем за 5 минут до отправки.",
                    limitations="Файл мог быть пересохранён или собран из готового текста.",
                    evidence={"file": name, "created": meta.get("created")},
                ))
        if att.get("kind") == "ipynb" and meta.get("code_cells", 0) >= 3 \
                and meta.get("executed_code_cells", 0) == 0:
            signals.append(Signal(
                signal_type="notebook_never_executed",
                level=Level.INFO,
                explanation=f"В ноутбуке {name} ни одна ячейка с кодом не выполнялась.",
                limitations="Ячейки могли быть очищены перед отправкой.",
                evidence={"file": name, "code_cells": meta.get("code_cells")},
            ))
    return signals
