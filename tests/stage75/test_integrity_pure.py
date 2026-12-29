"""Алгоритмы проверки добросовестности без базы данных."""

from datetime import UTC, datetime, timedelta

from app.integrity.fingerprint import compare, fingerprint_code, fingerprint_text
from app.integrity.flagging import should_flag
from app.integrity.levels import Level, cap_level
from app.integrity.normalize import python_tokens
from app.integrity.oral import generate_questions
from app.integrity.rules import generation_phrases, imports_outside_course, metadata_signals
from app.integrity.style import MIN_HISTORY, style_drift, style_features
from tests.stage75.samples import (
    ORIGINAL,
    TEXT_A,
    TEXT_B,
    RENAMED,
    SOLUTION_A,
    SOLUTION_B,
    STARTER,
    UNRELATED,
    style_fancy,
    style_plain,
)


def fp(source: str, path: str = "lab1.py"):
    return fingerprint_code({path: source})


# ---------------------------------------------------------------- сходство кода
def test_renaming_comments_docstrings_and_literals_do_not_hide_copying():
    c = compare(fp(ORIGINAL), fp(RENAMED))
    assert c.containment >= 0.95 and c.jaccard >= 0.9


def test_identifiers_are_not_part_of_tokens():
    a = [t.text for t in python_tokens("x = 1\nprint(x)\n")]
    b = [t.text for t in python_tokens("количество = 99\nprint(количество)\n")]
    assert a == b


def test_unrelated_programs_have_low_similarity():
    assert compare(fp(ORIGINAL), fp(UNRELATED)).containment < 0.25


def test_copy_with_added_code_is_still_detected():
    bigger = RENAMED + "\n\n" + UNRELATED
    c = compare(fp(ORIGINAL), fp(bigger))
    assert c.containment >= 0.9  # доля меньшего (оригинала), найденная в большем


def test_reordered_functions_are_still_similar():
    parts = RENAMED.split("\n\n\n")
    shuffled = "\n\n\n".join(reversed(parts))
    assert compare(fp(ORIGINAL), fp(shuffled)).containment >= 0.6


def test_starter_code_is_excluded_from_comparison():
    a, b, starter = fp(SOLUTION_A), fp(SOLUTION_B), fp(STARTER)
    raw = compare(a, b).containment
    cleaned = compare(a.minus(starter), b.minus(starter))
    assert raw > cleaned.containment and cleaned.containment < 0.3


def test_matched_ranges_point_to_lines_in_both_files():
    c = compare(fp(ORIGINAL), fp(RENAMED, "other.py"))
    assert "lab1.py" in c.ranges_a and "other.py" in c.ranges_b
    assert all(a <= b for a, b in c.ranges_a["lab1.py"])


def test_syntax_error_does_not_break_fingerprinting():
    broken = ORIGINAL.replace("def average(grades):", "def average(grades:")
    assert len(python_tokens(broken)) > 50 and len(fp(broken)) > 0


def test_multi_file_fingerprint_keeps_file_names():
    f = fingerprint_code({"a.py": ORIGINAL, "b.py": UNRELATED})
    paths = {pos.rpartition(":")[0] for pos in f.items.values()}
    assert paths == {"a.py", "b.py"}


def test_fingerprint_json_roundtrip():
    f = fp(ORIGINAL)
    from app.integrity.fingerprint import Fingerprint
    assert Fingerprint.from_json(f.to_json()).items == f.items


# ---------------------------------------------------------------- сходство текста
def test_text_fingerprint_detects_copy_with_additions():
    copy = "Новое введение от студента. " + TEXT_A + " Добавленное заключение."
    assert compare(fingerprint_text(TEXT_A), fingerprint_text(copy)).containment >= 0.9
    assert compare(fingerprint_text(TEXT_A), fingerprint_text(TEXT_B)).containment < 0.2


# ---------------------------------------------------------------- стиль
def test_style_features_exist_and_differ_between_styles():
    plain = style_features({"a.py": style_plain(1)})
    fancy = style_features({"a.py": style_fancy(1)})
    assert plain and fancy
    assert fancy["ident_len_mean"] > plain["ident_len_mean"] + 5
    assert fancy["docstring_ratio"] == 1.0 and plain["docstring_ratio"] == 0.0
    assert fancy["comment_density"] > plain["comment_density"]


def test_style_features_none_for_tiny_code():
    assert style_features({"a.py": "x = 1\n"}) is None


def test_style_drift_flags_a_sudden_change():
    history = [style_features({"a.py": style_plain(i)}) for i in range(4)]
    current = style_features({"a.py": style_fancy(9)})
    signal = style_drift(current, history)
    assert signal is not None and signal.signal_type == "style_drift"
    assert len(signal.evidence["features"]) >= 2 and signal.level in (Level.LOW, Level.MEDIUM)


def test_style_drift_quiet_for_consistent_author_and_short_history():
    history = [style_features({"a.py": style_plain(i)}) for i in range(4)]
    assert style_drift(style_features({"a.py": style_plain(9)}), history) is None
    assert style_drift(style_features({"a.py": style_fancy(9)}), history[: MIN_HISTORY - 1]) is None


# ---------------------------------------------------------------- правила
def test_generation_phrases_in_comments_and_docstrings():
    code = "# Here's the code you asked for\nx = 1\n"
    s = generation_phrases({"a.py": code})
    assert s and s.level == Level.MEDIUM and s.evidence["hits"][0]["line"] == 1
    doc = 'def f():\n    """As an AI language model, I compute this."""\n    return 1\n'
    assert generation_phrases({"a.py": doc})
    assert generation_phrases({"a.py": "# считаем сумму\nx = 1 + 2\n"}) is None
    assert generation_phrases({"a.py": "# вот код для проверки\nx = 1\n"})


def test_imports_outside_course():
    code = "import numpy\nimport os\nimport mymod\nfrom math import sqrt\n"
    s = imports_outside_course({"a.py": code}, ["math"], local_modules={"mymod.py"[:-3]})
    assert s and [m["module"] for m in s.evidence["modules"]] == ["numpy"]
    assert imports_outside_course({"a.py": code}, None) is None
    assert imports_outside_course({"a.py": "import math\n"}, ["math"]) is None


SUBMITTED = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


def docx_meta(minutes, revision=1, created=None, chars=5000):
    return {"filename": "r.docx", "kind": "docx", "status": "ok", "text_chars": chars,
            "metadata": {"total_editing_minutes": minutes, "revision": revision,
                         "created": created}}


def test_docx_metadata_signals():
    kinds = {s.signal_type for s in metadata_signals([docx_meta(1)], SUBMITTED)}
    assert kinds == {"docx_short_editing_time"}
    assert metadata_signals([docx_meta(45, revision=7)], SUBMITTED) == []
    assert metadata_signals([docx_meta(1, chars=300)], SUBMITTED) == []
    recent = (SUBMITTED - timedelta(minutes=2)).isoformat().replace("+00:00", "Z")
    kinds = {s.signal_type for s in metadata_signals([docx_meta(45, 5, recent)], SUBMITTED)}
    assert kinds == {"docx_created_just_before_submission"}


def test_notebook_never_executed_signal():
    nb = {"filename": "n.ipynb", "kind": "ipynb", "status": "ok",
          "metadata": {"code_cells": 5, "executed_code_cells": 0}}
    assert [s.signal_type for s in metadata_signals([nb], SUBMITTED)] == ["notebook_never_executed"]
    nb["metadata"]["executed_code_cells"] = 5
    assert metadata_signals([nb], SUBMITTED) == []


# ---------------------------------------------------------------- вопросы к защите
def test_oral_questions_reference_real_code():
    qs = generate_questions({"lab1.py": ORIGINAL})
    assert 3 <= len(qs) <= 5
    kinds = {q["kind"] for q in qs}
    assert {"function", "loop", "branch"} <= kinds
    fn = next(q for q in qs if q["kind"] == "function")
    assert fn["file"] == "lab1.py" and fn["lines"][0] <= fn["lines"][1]
    assert generate_questions({"lab1.py": ORIGINAL}) == qs  # детерминированно


def test_oral_questions_for_recursion_and_broken_code():
    rec = generate_questions({"a.py": UNRELATED})
    assert any(q["kind"] == "recursion" and "fib" in q["question"] for q in rec)
    broken = generate_questions({"a.py": "def f(:\n"})
    assert len(broken) == 3 and all(q["kind"] == "generic" for q in broken)


# ---------------------------------------------------------------- уровни
def test_levels_are_capped_until_calibrated():
    assert cap_level(Level.HIGH, False) == Level.LOW
    assert cap_level(Level.MEDIUM, False) == Level.LOW
    assert cap_level(Level.INFO, False) == Level.INFO
    assert cap_level(Level.HIGH, True) == Level.HIGH


def test_flag_rule():
    assert should_flag([("peer_similarity_code", Level.HIGH)])
    assert not should_flag([("peer_similarity_code", Level.MEDIUM)])
    assert not should_flag([("generation_phrases", Level.HIGH)])  # один не-сходственный сигнал
    assert should_flag([("generation_phrases", Level.MEDIUM), ("style_drift", Level.MEDIUM)])
    assert not should_flag([("generation_phrases", Level.MEDIUM), ("generation_phrases", Level.MEDIUM)])
    assert not should_flag([("style_drift", Level.LOW), ("docx_short_editing_time", Level.LOW)])
    assert not should_flag([])


def test_every_signal_has_well_typed_fields():
    """Поля должны ложиться в колонки БД: текст в текстовые, число или None в score."""
    recent = (SUBMITTED - timedelta(minutes=2)).isoformat().replace("+00:00", "Z")
    notebook = {"filename": "n.ipynb", "kind": "ipynb", "status": "ok",
                "metadata": {"code_cells": 5, "executed_code_cells": 0}}
    history = [style_features({"a.py": style_plain(i)}) for i in range(4)]
    signals = (
        metadata_signals([docx_meta(1, 1, recent), notebook], SUBMITTED)
        + [generation_phrases({"a.py": "# as an ai model\nx = 1\n"}),
           imports_outside_course({"a.py": "import numpy\n"}, ["math"]),
           style_drift(style_features({"a.py": style_fancy(9)}), history)]
    )
    signals = [s for s in signals if s]
    assert len(signals) >= 6
    for s in signals:
        assert isinstance(s.signal_type, str) and isinstance(s.level, Level)
        assert isinstance(s.explanation, str) and s.explanation, s.signal_type
        assert isinstance(s.limitations, str) and s.limitations, s.signal_type
        assert s.score is None or isinstance(s.score, float), s.signal_type
        assert isinstance(s.evidence, dict), s.signal_type
