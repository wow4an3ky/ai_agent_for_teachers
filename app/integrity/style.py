"""Профиль стиля автора и отклонение текущей работы от его прошлых работ."""

import ast
import io
import re
import statistics
import tokenize

from app.integrity.levels import Level
from app.integrity.normalize import BUILTINS
from app.integrity.signals import Signal

FEATURES = (
    "ident_len_mean", "snake_case_ratio", "camel_case_ratio", "comment_density",
    "docstring_ratio", "type_hint_ratio", "avg_func_len", "avg_line_len", "blank_ratio",
)
# Минимальный «шум» признака: отклонения меньше этого не считаются значимыми
ABS_FLOOR = {
    "ident_len_mean": 1.5, "snake_case_ratio": 0.15, "camel_case_ratio": 0.15,
    "comment_density": 0.08, "docstring_ratio": 0.25, "type_hint_ratio": 0.25,
    "avg_func_len": 4.0, "avg_line_len": 6.0, "blank_ratio": 0.06,
}
Z_THRESHOLD = 3.0
MIN_HISTORY = 3
_CAMEL = re.compile(r"^[a-z]+(?:[A-Z][a-z0-9]*)+$")


def _identifiers(tree: ast.AST) -> list[str]:
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id not in BUILTINS:
            names.append(node.id)
        elif isinstance(node, ast.arg):
            names.append(node.arg)
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            names.append(node.name)
    return [n for n in names if n != "_"]


def _comment_lines(source: str) -> int:
    count = 0
    try:
        for tok in tokenize.generate_tokens(io.StringIO(source).readline):
            if tok.type == tokenize.COMMENT:
                count += 1
    except (tokenize.TokenError, IndentationError, SyntaxError):
        pass
    return count


def style_features(files: dict[str, str]) -> dict[str, float] | None:
    """Признаки стиля по всем .py файлам работы. None, если кода слишком мало."""
    idents: list[str] = []
    funcs = documented = hinted = 0
    func_lines: list[int] = []
    comment_lines = code_lines = blank = total_lines = 0
    line_lengths: list[int] = []
    for source in files.values():
        try:
            tree = ast.parse(source)
        except (SyntaxError, ValueError, RecursionError):
            continue
        idents += _identifiers(tree)
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                funcs += 1
                documented += bool(ast.get_docstring(node))
                hinted += bool(node.returns or any(a.annotation for a in node.args.args))
                end = getattr(node, "end_lineno", node.lineno) or node.lineno
                func_lines.append(end - node.lineno + 1)
        comment_lines += _comment_lines(source)
        for line in source.splitlines():
            total_lines += 1
            if not line.strip():
                blank += 1
            else:
                code_lines += 1
                line_lengths.append(len(line.rstrip()))
    if code_lines < 10 or len(idents) < 5:
        return None
    return {
        "ident_len_mean": statistics.fmean(len(i) for i in idents),
        "snake_case_ratio": sum("_" in i for i in idents) / len(idents),
        "camel_case_ratio": sum(bool(_CAMEL.match(i)) for i in idents) / len(idents),
        "comment_density": comment_lines / code_lines,
        "docstring_ratio": documented / funcs if funcs else 0.0,
        "type_hint_ratio": hinted / funcs if funcs else 0.0,
        "avg_func_len": statistics.fmean(func_lines) if func_lines else 0.0,
        "avg_line_len": statistics.fmean(line_lengths),
        "blank_ratio": blank / total_lines if total_lines else 0.0,
    }


def build_profile(history: list[dict[str, float]]) -> dict:
    profile: dict = {"n": len(history), "mean": {}, "std": {}}
    for name in FEATURES:
        values = [h[name] for h in history if name in h]
        if values:
            profile["mean"][name] = statistics.fmean(values)
            profile["std"][name] = statistics.pstdev(values) if len(values) > 1 else 0.0
    return profile


def style_drift(current: dict[str, float], history: list[dict[str, float]]) -> Signal | None:
    """Сигнал, если стиль заметно отличается от прошлых работ по нескольким признакам."""
    if len(history) < MIN_HISTORY:
        return None
    profile = build_profile(history)
    flagged = []
    for name in FEATURES:
        if name not in current or name not in profile["mean"]:
            continue
        mean, std = profile["mean"][name], profile["std"][name]
        denom = max(std, 0.25 * abs(mean), ABS_FLOOR[name])
        z = abs(current[name] - mean) / denom
        if z >= Z_THRESHOLD:
            flagged.append({"feature": name, "current": round(current[name], 3),
                            "usual": round(mean, 3), "z": round(z, 1)})
    if len(flagged) < 2:
        return None
    level = Level.MEDIUM if len(flagged) >= 4 else Level.LOW
    names = ", ".join(f["feature"] for f in flagged)
    return Signal(
        signal_type="style_drift",
        level=level,
        score=float(len(flagged)),
        explanation=(f"Стиль кода заметно отличается от {len(history)} прошлых работ студента "
                     f"по признакам: {names}."),
        limitations=("Стиль меняется естественно: новая тема, другой редактор, помощь друга или "
                     "преподавателя, шаблон из задания. Сигнал сам по себе ничего не доказывает."),
        evidence={"features": flagged, "history_size": len(history)},
    )
