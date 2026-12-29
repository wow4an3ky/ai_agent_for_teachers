"""Калибровка порогов сходства: сколько копий находится и сколько честных работ ложно помечается.

Чистые функции без базы данных. Размеченные пары: label «copy» (копия) или «independent»
(независимая работа).
"""

import ast
import builtins
import csv
import re
from dataclasses import dataclass
from pathlib import Path

from app.integrity.calibration_data import TASKS
from app.integrity.fingerprint import compare, fingerprint_code
from app.services.extraction.extractors import decode_text

COPY, INDEPENDENT = "copy", "independent"
MIN_FINGERPRINTS = 15
GRID = [round(0.10 + 0.05 * i, 2) for i in range(18)]  # 0.10 ... 0.95
BUILTINS = set(dir(builtins))


# ---------------------------------------------------------------- приёмы маскировки копий
def _defined_names(source: str) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            names.add(node.name)
        elif isinstance(node, ast.arg):
            names.add(node.arg)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
    return {n for n in names if n not in BUILTINS and n != "self" and not n.startswith("__")}


def rename_identifiers(source: str) -> str:
    """Все имена функций и переменных заменяются на новые (интерфейс сохраняется отдельно)."""
    result = source
    for i, name in enumerate(sorted(_defined_names(source), key=len, reverse=True), start=1):
        # не трогаем атрибуты (.name) и управляющие последовательности в строках (\n)
        result = re.sub(rf"(?<![\\\w.]){re.escape(name)}\b", f"item_{i}", result)
    return result


def rewrite_comments_and_literals(source: str) -> str:
    """Другие комментарии, docstring и числа в коде."""
    out = []
    for line in source.splitlines():
        line = re.sub(r"\b\d+\b", lambda m: str(int(m.group(0)) + 7), line)
        out.append(line)
    return "# переписано вручную\n" + "\n".join(out) + "\n"


def _top_level_segments(source: str) -> tuple[list[str], list[str]]:
    """(не функции: импорты и прочее, функции) как фрагменты исходного текста."""
    lines = source.splitlines()
    others, defs = [], []
    for node in ast.parse(source).body:
        start = min([node.lineno] + [d.lineno for d in getattr(node, "decorator_list", [])])
        text = "\n".join(lines[start - 1: node.end_lineno])
        (defs if isinstance(node, ast.FunctionDef | ast.ClassDef) else others).append(text)
    return others, defs


def reorder_functions(source: str) -> str:
    others, defs = _top_level_segments(source)
    return "\n".join(others) + "\n\n\n" + "\n\n\n".join(reversed(defs)) + "\n"


def add_unrelated_code(source: str, extra: str) -> str:
    return source.rstrip() + "\n\n\n" + extra


def partial_copy(source: str, extra: str, keep: float = 0.5) -> str:
    """Скопирована примерно половина функций, остальное написано самостоятельно."""
    others, defs = _top_level_segments(source)
    kept = defs[: max(1, round(len(defs) * keep))]
    return "\n".join(others) + "\n\n\n" + "\n\n\n".join(kept) + "\n\n\n" + extra


TRANSFORMS = ("rename", "comments", "reorder", "extra", "partial")
STRONG_TRANSFORMS = ("rename", "comments", "reorder", "extra")  # копия целиком


# ---------------------------------------------------------------- пары и оценка
@dataclass
class PairScore:
    label: str
    kind: str  # приём маскировки или same_task / cross_task
    a: str
    b: str
    score: float | None  # None: слишком мало кода для сравнения


def score_pair(src_a: str, src_b: str) -> float | None:
    fa, fb = fingerprint_code({"a.py": src_a}), fingerprint_code({"a.py": src_b})
    if min(len(fa), len(fb)) < MIN_FINGERPRINTS:
        return None
    return compare(fa, fb).containment


def builtin_pairs() -> list[PairScore]:
    impls = [(f"{task}/{name}", src) for task, variants in TASKS.items()
             for name, src in variants.items()]
    all_sources = [src for _, src in impls]
    pairs: list[PairScore] = []

    for label_a, src in impls:
        extra = next(s for s in all_sources if s is not src and not s.startswith(src[:40]))
        extra_other_task = next(s for (lab, s) in impls if lab.split("/")[0] != label_a.split("/")[0])
        variants = {
            "rename": rename_identifiers(src),
            "comments": rewrite_comments_and_literals(src),
            "reorder": reorder_functions(src),
            "extra": add_unrelated_code(src, extra_other_task),
            "partial": partial_copy(src, extra_other_task),
        }
        for kind, copy in variants.items():
            pairs.append(PairScore(COPY, kind, label_a, f"{label_a}~{kind}", score_pair(src, copy)))

    for i, (la, sa) in enumerate(impls):
        for lb, sb in impls[i + 1:]:
            same = la.split("/")[0] == lb.split("/")[0]
            pairs.append(PairScore(INDEPENDENT, "same_task" if same else "cross_task", la, lb,
                                   score_pair(sa, sb)))
    return pairs


def load_pairs_csv(path: Path) -> list[PairScore]:
    """CSV с колонками file_a, file_b, label (copy | independent); пути относительно CSV."""
    pairs = []
    with path.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            label = row["label"].strip().lower()
            if label not in (COPY, INDEPENDENT):
                raise ValueError(f"label должен быть copy или independent, получено: {label!r}")
            sources = []
            for key in ("file_a", "file_b"):
                data = (path.parent / row[key].strip()).read_bytes()
                sources.append(decode_text(data)[0])
            pairs.append(PairScore(label, "user_data", row["file_a"], row["file_b"],
                                   score_pair(*sources)))
    return pairs


@dataclass
class ThresholdRow:
    threshold: float
    true_pos: int
    false_pos: int
    false_neg: int
    true_neg: int

    @property
    def recall(self) -> float:
        d = self.true_pos + self.false_neg
        return self.true_pos / d if d else 0.0

    @property
    def false_flag_rate(self) -> float:
        d = self.false_pos + self.true_neg
        return self.false_pos / d if d else 0.0

    @property
    def precision(self) -> float:
        d = self.true_pos + self.false_pos
        return self.true_pos / d if d else 1.0


def evaluate(pairs: list[PairScore], thresholds=GRID) -> list[ThresholdRow]:
    scored = [p for p in pairs if p.score is not None]
    rows = []
    for t in thresholds:
        tp = sum(p.label == COPY and p.score >= t for p in scored)
        fn = sum(p.label == COPY and p.score < t for p in scored)
        fp = sum(p.label == INDEPENDENT and p.score >= t for p in scored)
        tn = sum(p.label == INDEPENDENT and p.score < t for p in scored)
        rows.append(ThresholdRow(t, tp, fp, fn, tn))
    return rows


def scores_of(pairs: list[PairScore], label: str, kinds: tuple[str, ...] | None = None) -> list[float]:
    return [p.score for p in pairs
            if p.score is not None and p.label == label and (kinds is None or p.kind in kinds)]


def suggest_thresholds(negatives: list[float], max_fpr: float = 0.0) -> dict:
    """Пороги выше самого высокого сходства честных работ с запасом.

    Допустимая доля ложных флагов max_fpr: при 0 порог ставится выше максимума среди честных.
    """
    if not negatives:
        raise ValueError("Нет независимых пар: нечего калибровать")
    ordered = sorted(negatives)
    idx = min(len(ordered) - 1, int(len(ordered) * (1 - max_fpr)))
    cut = ordered[-1] if max_fpr == 0 else ordered[idx]
    return {
        "low": round(min(0.95, cut + 0.05), 2),
        "medium": round(min(0.95, cut + 0.15), 2),
        "high": round(min(0.95, cut + 0.30), 2),
        "highest_independent_score": round(max(negatives), 3),
        "max_fpr": max_fpr,
    }
