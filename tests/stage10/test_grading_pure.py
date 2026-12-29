"""Правила оценивания, форматирование отчётов и проверка пароля. Без базы данных."""

import base64

from app.core.auth import check_basic_auth
from app.services.grading_rules import GradeRow, compute_auto_score, final_grade
from app.services.report_format import gradebook_csv, gradebook_html, safe_csv_cell


def score(**kw):
    base = dict(max_score=100.0, run_status="failed", passed=0, failed=0, errors=0,
                is_late=False, late_minutes=0, late_policy="accept_flag", penalty_per_day=10.0)
    base.update(kw)
    return compute_auto_score(**base)


# ---------------------------------------------------------------- автооценка
def test_score_is_share_of_passed_tests():
    assert score(passed=3, failed=1).score == 75.0
    assert score(run_status="passed", passed=4).score == 100.0
    assert score(passed=1, failed=1, errors=1, max_score=30).score == 10.0


def test_errors_count_as_failed_tests():
    assert score(passed=1, failed=0, errors=1).score == 50.0


def test_zero_scores_for_broken_or_limited_runs():
    for status in ("collection_error", "timeout", "oom_or_killed", "output_limit", "no_solution"):
        r = score(run_status=status)
        assert r.score == 0.0 and r.note, status


def test_no_score_when_teacher_action_is_needed():
    assert score(run_status=None).score is None
    assert score(run_status="runner_error").score is None
    assert score(run_status="no_tests").score is None
    assert score(run_status="passed", passed=0).score is None  # нет результатов


def test_late_penalty_per_started_day():
    full = dict(run_status="passed", passed=2, is_late=True, late_policy="penalty")
    assert score(**full, late_minutes=3).score == 90.0
    assert score(**full, late_minutes=1440).score == 90.0  # ровно сутки
    assert score(**full, late_minutes=1441).score == 80.0  # вторые сутки начались
    assert score(**full, late_minutes=60 * 24 * 20).score == 0.0  # не ниже нуля
    r = score(**full, late_minutes=3)
    assert r.penalty_percent == 10.0 and "штраф" in r.note


def test_no_penalty_unless_policy_is_penalty():
    r = score(run_status="passed", passed=2, is_late=True, late_minutes=500, late_policy="accept_flag")
    assert r.score == 100.0 and r.penalty_percent == 0


def test_score_is_rounded():
    assert score(passed=1, failed=2, max_score=10).score == 3.33


# ---------------------------------------------------------------- итоговая оценка
def row(i, source, score_, status="needs_teacher_review", decision=None):
    return GradeRow(i, source, score_, status, decision)


def test_final_grade_without_rows():
    assert final_grade([]).state == "none"


def test_final_grade_auto_only():
    f = final_grade([row(1, "auto", 60.0)])
    assert (f.score, f.state, f.source) == (60.0, "auto", "auto")
    assert final_grade([row(1, "auto", 60.0, "approved")]).state == "approved"


def test_teacher_override_beats_auto_even_when_auto_is_newer():
    f = final_grade([row(1, "auto", 50.0), row(2, "teacher", 80.0, "approved", "override"),
                     row(3, "auto", 100.0)])
    assert (f.score, f.state, f.stale_auto) == (80.0, "overridden", True)


def test_teacher_approval_and_rejection():
    f = final_grade([row(1, "auto", 50.0), row(2, "teacher", 50.0, "approved", "approve"),
                     row(3, "auto", 50.0)])
    assert (f.state, f.stale_auto) == ("approved", False)  # балл тот же — не «устарела»
    f = final_grade([row(1, "auto", 50.0), row(2, "teacher", None, "rejected", "reject")])
    assert (f.score, f.state) == (None, "rejected")


def test_latest_teacher_decision_wins():
    f = final_grade([row(1, "teacher", 10.0, "approved", "override"),
                     row(2, "teacher", 90.0, "approved", "override")])
    assert f.score == 90.0


# ---------------------------------------------------------------- отчёты
def make_row(**kw):
    base = {"student_id": 1, "full_name": "Иван Иванов", "email": "ivan@example.com", "attempts": 2,
            "submission_id": 5, "status_label": "registered", "is_late": False, "late_minutes": None,
            "tests_status": "passed", "tests_passed": 3, "tests_total": 4, "auto_score": 75.0,
            "grade_state": "auto", "final_score": 75.0, "stale_auto": False,
            "integrity_state": "none", "integrity_max_level": None}
    base.update(kw)
    return base


def test_csv_cell_blocks_spreadsheet_formulas():
    assert safe_csv_cell("=1+1") == "'=1+1"
    assert safe_csv_cell("+7 999") == "'+7 999"
    assert safe_csv_cell("@SUM(A1)") == "'@SUM(A1)"
    assert safe_csv_cell("Иван") == "Иван" and safe_csv_cell(None) == ""


def test_gradebook_csv_layout():
    text = gradebook_csv([make_row(), make_row(full_name="=HYPERLINK(1)", email="x@y.z",
                                                 auto_score=None, final_score=None)])
    lines = text.strip().split("\r\n")
    assert lines[0].startswith("Студент;Email;Попыток")
    assert lines[1].split(";")[0] == "Иван Иванов" and ";3/4;75;" in lines[1]
    assert lines[2].split(";")[0] == "'=HYPERLINK(1)"


def test_gradebook_html_escapes_everything():
    rows = [make_row(full_name="<script>alert(1)</script>", email="a@b.c<img>")]
    html = gradebook_html("Лаба <b>1</b>", "Группа & Ко", rows,
                          {"assignment_id": 1, "students": 1, "submitted": 1,
                           "average_final": 75.0, "integrity_pending": 0})
    assert "<script>alert" not in html and "&lt;script&gt;" in html
    assert "<b>1</b>" not in html and "&amp;" in html and "<img>" not in html


# ---------------------------------------------------------------- пароль
def basic(user, password):
    return "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()


def test_basic_auth_check():
    assert check_basic_auth(basic("admin", "secret"), "admin", "secret")
    assert not check_basic_auth(basic("admin", "wrong"), "admin", "secret")
    assert not check_basic_auth(basic("root", "secret"), "admin", "secret")
    assert not check_basic_auth(None, "admin", "secret")
    assert not check_basic_auth("Bearer abc", "admin", "secret")
    assert not check_basic_auth("Basic !!!notbase64", "admin", "secret")
    assert check_basic_auth(basic("admin", "pa:ss"), "admin", "pa:ss")  # двоеточие в пароле
    assert check_basic_auth(basic("админ", "пароль"), "админ", "пароль")
