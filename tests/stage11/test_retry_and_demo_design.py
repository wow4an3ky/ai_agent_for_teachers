"""Повторы и проверка замысла демо-данных. Без базы данных и без Docker."""

import tempfile
from pathlib import Path

from app.core.retry import next_delay, retry
from app.demo import solutions as sol
from app.integrity.fingerprint import compare, fingerprint_code
from tests.stage11.helpers import exec_tests


# ---------------------------------------------------------------- повторы
def test_retry_succeeds_after_failures_with_growing_pauses():
    calls, sleeps = [], []

    def flaky():
        calls.append(1)
        if len(calls) < 3:
            raise ConnectionError("временный сбой")
        return "ok"

    assert retry(flaky, attempts=3, sleep=sleeps.append) == "ok"
    assert len(calls) == 3 and sleeps == [1.0, 2.0]


def test_retry_gives_up_and_raises_last_error():
    sleeps = []

    def always():
        raise ValueError("нет")

    try:
        retry(always, attempts=3, sleep=sleeps.append)
    except ValueError as exc:
        assert str(exc) == "нет" and sleeps == [1.0, 2.0]  # после последней попытки не ждём
    else:
        raise AssertionError("ожидалось исключение")


def test_retry_only_catches_requested_errors_and_calls_hook():
    seen = []
    try:
        retry(lambda: 1 / 0, attempts=3, retry_on=(KeyError,), sleep=lambda s: None)
    except ZeroDivisionError:
        pass
    else:
        raise AssertionError("ZeroDivisionError не должен перехватываться")

    n = []

    def once():
        n.append(1)
        if len(n) == 1:
            raise KeyError("x")
        return 5

    assert retry(once, attempts=2, retry_on=(KeyError,), sleep=lambda s: None,
                 on_retry=lambda i, e, d: seen.append((i, d))) == 5
    assert seen == [(1, 1.0)]


def test_retry_pause_is_capped():
    sleeps = []
    try:
        retry(lambda: 1 / 0, attempts=6, base_delay=10, max_delay=25, sleep=sleeps.append)
    except ZeroDivisionError:
        pass
    assert sleeps == [10, 20, 25, 25, 25]


def test_worker_delay_grows_with_failures_and_is_capped():
    assert next_delay(300, 0) == 300
    assert next_delay(300, 1) == 600 and next_delay(300, 3) == 2400
    assert next_delay(300, 10) == 3600


# ---------------------------------------------------------------- замысел демо
def run_solution(source: str):
    with tempfile.TemporaryDirectory() as tmp:
        work, tests = Path(tmp) / "ws", Path(tmp) / "t"
        work.mkdir()
        tests.mkdir()
        (work / "lab1.py").write_text(source, encoding="utf-8")
        (tests / "test_assignment.py").write_text(sol.TESTS_SOURCE, encoding="utf-8")
        return exec_tests(work, tests / "test_assignment.py")


def test_demo_solutions_give_the_intended_test_results():
    expected = {"IVAN_OK": (5, 5), "PETR_COPY": (5, 5), "MARIA_PARTIAL": (2, 5),
                "MARIA_FIXED": (5, 5), "OLEG_LATE": (5, 5), "DMITRY_PHRASE": (5, 5)}
    for name, (passed, total) in expected.items():
        o = run_solution(getattr(sol, name))
        assert (o.passed, o.total) == (passed, total), name
    assert run_solution("def average(:\n").status.value == "collection_error"


def test_only_the_copy_pair_is_similar_in_the_demo():
    names = ["IVAN_OK", "PETR_COPY", "MARIA_PARTIAL", "MARIA_FIXED", "OLEG_LATE", "DMITRY_PHRASE"]
    prints = {n: fingerprint_code({"lab1.py": getattr(sol, n)}) for n in names}
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            if a.startswith("MARIA") and b.startswith("MARIA"):
                continue  # две попытки одной студентки не сравниваются
            score = compare(prints[a], prints[b]).containment
            if {a, b} == {"IVAN_OK", "PETR_COPY"}:
                assert score >= 0.95
            else:
                assert score < 0.40, (a, b, score)
