"""Калибровка порогов и ER-диаграмма. Без базы данных и без Docker."""

import ast
import csv
import tempfile
from pathlib import Path

from app.integrity import calibration as cal
from app.integrity.calibration_data import TASKS
from app.integrity.config import IntegrityConfig


def function_names(source: str) -> set[str]:
    return {n.name for n in ast.parse(source).body if isinstance(n, ast.FunctionDef)}


def load(source: str) -> dict:
    namespace: dict = {}
    exec(compile(source, "<solution>", "exec"), namespace)  # собственный код проекта
    return namespace


# ---------------------------------------------------------------- набор данных
INTERFACE = {
    "grades": {"average", "best_student", "normalize", "report"},
    "words": {"count_words", "top_words", "unique_words", "longest_word"},
    "numbers": {"is_prime", "primes_up_to", "fibonacci", "gcd", "digits_sum"},
}


def test_all_solutions_of_a_task_share_the_same_interface():
    assert set(TASKS) == set(INTERFACE)
    for task, impls in TASKS.items():
        assert len(impls) >= 3, task
        for name, src in impls.items():
            assert INTERFACE[task] <= function_names(src), (task, name)


def test_independent_solutions_really_behave_the_same():
    for name, src in TASKS["words"].items():
        ns = load(src)
        assert ns["count_words"]("Hi, hi! a") == {"hi": 2, "a": 1}, name
        assert ns["top_words"]("a b a c c c", 2) == [("c", 3), ("a", 2)], name
        assert ns["unique_words"]("b a b") == ["a", "b"], name
        assert ns["longest_word"]("aa bbbb ccc") == "bbbb", name
    primes = [2, 3, 5, 7, 11, 13, 17, 19, 23, 29]
    for name, src in TASKS["numbers"].items():
        ns = load(src)
        assert [n for n in range(31) if ns["is_prime"](n)] == primes, name
        assert ns["primes_up_to"](30) == primes, name
        assert (ns["fibonacci"](10), ns["gcd"](48, 18), ns["digits_sum"](1234)) == (55, 6, 10), name


# ---------------------------------------------------------------- приёмы маскировки
def test_transforms_keep_code_valid_and_change_the_text():
    for task, impls in TASKS.items():
        for name, src in impls.items():
            extra = TASKS["numbers"]["loops"]
            for out in (cal.rename_identifiers(src), cal.rewrite_comments_and_literals(src),
                        cal.reorder_functions(src), cal.add_unrelated_code(src, extra),
                        cal.partial_copy(src, extra)):
                ast.parse(out)
            assert cal.rename_identifiers(src) != src, (task, name)


def test_rename_keeps_attributes_and_escape_sequences():
    src = "def f(n):\n    items = n.items()\n    return '\\n'.join(items)\n"
    out = cal.rename_identifiers(src)
    assert ".items()" in out and "'\\n'" in out and "item_" in out
    compile(out, "<renamed>", "exec")


def test_full_copies_are_found_and_partial_copies_are_in_between():
    pairs = cal.builtin_pairs()
    by_kind = lambda k: [p.score for p in pairs if p.kind == k and p.score is not None]  # noqa: E731
    for kind in ("rename", "comments", "extra"):
        assert min(by_kind(kind)) >= 0.99, kind
    assert min(by_kind("reorder")) >= 0.65
    assert all(0.25 <= s < 0.95 for s in by_kind("partial"))
    assert max(by_kind("cross_task")) < 0.25


def test_default_threshold_has_no_false_flags_on_honest_solutions():
    pairs = cal.builtin_pairs()
    honest = cal.scores_of(pairs, cal.INDEPENDENT)
    assert max(honest) < IntegrityConfig().sim_low  # порог 0.45 выше самых похожих честных работ
    strong = cal.scores_of(pairs, cal.COPY, cal.STRONG_TRANSFORMS)
    assert min(strong) >= IntegrityConfig().sim_low


# ---------------------------------------------------------------- метрики
def pair(label, score, kind="x"):
    return cal.PairScore(label, kind, "a", "b", score)


def test_threshold_metrics():
    pairs = [pair("copy", 0.9), pair("copy", 0.6), pair("copy", 0.3),
             pair("independent", 0.5), pair("independent", 0.1), pair("independent", 0.2),
             pair("independent", None)]  # без оценки не учитывается
    row = cal.evaluate(pairs, [0.55])[0]
    assert (row.true_pos, row.false_neg, row.false_pos, row.true_neg) == (2, 1, 0, 3)
    assert row.recall == 2 / 3 and row.false_flag_rate == 0 and row.precision == 1.0
    row = cal.evaluate(pairs, [0.4])[0]
    assert (row.true_pos, row.false_pos) == (2, 1) and row.precision == 2 / 3


def test_suggested_thresholds_sit_above_honest_work():
    s = cal.suggest_thresholds([0.1, 0.2, 0.4])
    assert (s["low"], s["medium"], s["high"]) == (0.45, 0.55, 0.7)
    assert s["highest_independent_score"] == 0.4
    relaxed = cal.suggest_thresholds([0.1, 0.2, 0.4], max_fpr=0.34)
    assert relaxed["low"] < s["low"]  # допускаем часть ложных — порог ниже
    assert cal.suggest_thresholds([0.99])["high"] == 0.95  # потолок
    try:
        cal.suggest_thresholds([])
    except ValueError:
        pass
    else:
        raise AssertionError("без независимых пар калибровать нельзя")


# ---------------------------------------------------------------- свои данные из CSV
def test_load_pairs_from_csv_with_utf8_and_cp1251_files():
    original = TASKS["numbers"]["loops"]
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "a.py").write_text(original, encoding="utf-8")
        (d / "b.py").write_bytes(cal.rename_identifiers(original).replace(
            "def ", "# функция\ndef ").encode("cp1251"))
        (d / "c.py").write_text(TASKS["words"]["loops"], encoding="utf-8")
        with (d / "pairs.csv").open("w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(["file_a", "file_b", "label"])
            w.writerow(["a.py", "b.py", "copy"])
            w.writerow(["a.py", "c.py", "independent"])
        pairs = cal.load_pairs_csv(d / "pairs.csv")
        assert [p.label for p in pairs] == ["copy", "independent"]
        assert pairs[0].score >= 0.95 and pairs[1].score < 0.3

        with (d / "bad.csv").open("w", encoding="utf-8", newline="") as f:
            f.write("file_a,file_b,label\na.py,b.py,maybe\n")
        try:
            cal.load_pairs_csv(d / "bad.csv")
        except ValueError:
            pass
        else:
            raise AssertionError("неверная метка должна отклоняться")


# ---------------------------------------------------------------- ER-диаграмма
def test_er_diagram_lists_every_table_and_relation():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "gen_er", Path(__file__).resolve().parents[2] / "scripts" / "gen_er_diagram.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    text = mod.render()
    tables = mod.collect()
    assert {"students", "submissions", "sandbox_runs", "pipeline_runs"} <= set(tables)
    assert "erDiagram" in text and 'students ||--o{ submissions : "student_id"' in text
    assert "int id PK" in text
