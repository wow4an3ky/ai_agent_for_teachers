from datetime import UTC, datetime, timedelta

from app.database.models.enums import CountedAttemptPolicy as P
from app.services.assignment_codes import match_codes, normalize_code
from app.services.submission_rules import Attempt, choose_counted, compute_lateness

D = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


def test_no_deadline_is_never_late():
    assert compute_lateness(D, None, 0) == (False, 0)


def test_on_time_exactly_at_deadline():
    assert compute_lateness(D, D, 0) == (False, 0)


def test_late_minutes_rounded_up():
    assert compute_lateness(D + timedelta(seconds=61), D, 0) == (True, 2)


def test_grace_period_moves_the_deadline():
    assert compute_lateness(D + timedelta(minutes=10), D, 15) == (False, 0)
    assert compute_lateness(D + timedelta(minutes=16), D, 15) == (True, 1)


def test_naive_datetimes_are_treated_as_utc():
    assert compute_lateness(D.replace(tzinfo=None) + timedelta(minutes=5), D, 0) == (True, 5)


def attempts(*specs):
    return [Attempt(n, eligible, late) for n, eligible, late in specs]


def test_last_on_time_prefers_on_time_over_later_late_attempt():
    a = attempts((1, True, False), (2, True, True))
    assert choose_counted(a, P.LAST_ON_TIME) == 1


def test_last_on_time_falls_back_to_last_late():
    a = attempts((1, True, True), (2, True, True))
    assert choose_counted(a, P.LAST_ON_TIME) == 2


def test_last_first_best():
    a = attempts((1, True, False), (2, True, False), (3, True, True))
    assert choose_counted(a, P.LAST) == 3
    assert choose_counted(a, P.FIRST) == 1
    assert choose_counted(a, P.BEST) == 3


def test_ineligible_attempts_are_skipped():
    a = attempts((1, True, False), (2, False, False))
    assert choose_counted(a, P.LAST) == 1
    assert choose_counted(attempts((1, False, False)), P.LAST) is None
    assert choose_counted([], P.LAST) is None


def test_normalize_code():
    assert normalize_code("  lab_01 ") == "LAB-01"
    assert normalize_code("дз 3") == "ДЗ-3"


def test_match_codes_variants():
    assert match_codes("LAB-01 Иванов", ["LAB-01"]) == ["LAB-01"]
    assert match_codes("Re: lab 01 Иванов", ["LAB-01"]) == ["LAB-01"]
    assert match_codes("ДЗ_3 Петров", ["ДЗ-3"]) == ["ДЗ-3"]
    assert match_codes("lab-01", ["LAB-01", "LAB-02"]) == ["LAB-01"]


def test_match_codes_does_not_match_inside_other_words():
    assert match_codes("LAB-010 Иванов", ["LAB-01"]) == []
    assert match_codes("XLAB-01", ["LAB-01"]) == []
    assert match_codes("моя работа", ["LAB-01"]) == []


def test_longer_code_wins_over_its_prefix():
    assert match_codes("LAB-01-2 Иванов", ["LAB-01", "LAB-01-2"]) == ["LAB-01-2"]
