from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.database.models import (
    Assignment,
    Attachment,
    Email,
    EvaluationResult,
    IntegrityReview,
    RetentionLog,
    SandboxRun,
    Submission,
    SubmissionFingerprint,
)
from app.database.models.enums import IntegrityReviewStatus, LatePolicy
from app.integrity.config import IntegrityConfig
from app.sandbox.results import Limits, RunOutcome, RunStatus
from app.services.grading_service import (
    GradingError,
    apply_teacher_grade,
    build_gradebook,
    compute_pending,
    grade_rows,
)
from app.services.grading_rules import final_grade
from app.services.integrity_service import analyze_pending
from app.services.retention import run_retention
from app.services.sandbox_service import run_submission_tests, store_tests
from tests.stage5.helpers import NOW
from tests.stage7.helpers import SOLUTION, TESTS_SRC, FakeRunner, passed_outcome
from tests.stage75.helpers import FakeGmail, add_student, make_world, submit

IVAN = "ivan@example.com"
PASSED = {"nodeid": "t::a", "outcome": "passed", "duration": 0.01, "message": None}
FAILED = {"nodeid": "t::b", "outcome": "failed", "duration": 0.01, "message": "assert 1 == 2"}
HALF = RunOutcome(RunStatus.FAILED, 1, 10, tests=[PASSED, FAILED])


def setup(session, store, *, late_policy=LatePolicy.ACCEPT_FLAG, deadline=None, received=NOW,
          with_petr=False):
    make_world(session, deadline=deadline, late_policy=late_policy)
    if with_petr:
        add_student(session, session.scalar(select(Assignment)).group_id, "petr@example.com")
    gmail = FakeGmail()
    submit(session, store, gmail, "m1", IVAN, {"lab1.py": SOLUTION}, received_at=received)
    assignment = session.scalar(select(Assignment))
    store_tests(session, assignment, TESTS_SRC.encode(), store)
    return assignment, session.scalar(select(Submission))


def run_tests(session, sub, store, outcome=None):
    return run_submission_tests(session, sub, FakeRunner(outcome or passed_outcome()), store, Limits())


def results(session, sub):
    return session.scalars(select(EvaluationResult).where(
        EvaluationResult.submission_id == sub.id).order_by(EvaluationResult.id)).all()


# ---------------------------------------------------------------- автооценка
def test_auto_score_follows_test_results_and_is_idempotent(session, tmp_path):
    a, sub = setup(session, tmp_path)
    run_tests(session, sub, tmp_path, HALF)
    s = compute_pending(session)
    assert (s.computed, s.unchanged) == (1, 0)
    row = results(session, sub)[0]
    assert row.score == 50.0 and row.review_status.value == "needs_teacher_review"
    assert row.result_json["source"] == "auto" and row.result_json["tests"]["passed"] == 1

    assert compute_pending(session).unchanged == 1  # ничего не изменилось
    assert len(results(session, sub)) == 1

    run_tests(session, sub, tmp_path)  # тесты прошли целиком
    compute_pending(session)
    assert [r.score for r in results(session, sub)] == [50.0, 100.0]


def test_no_auto_score_without_tests(session, tmp_path):
    a, sub = setup(session, tmp_path)
    a.tests_path = None
    session.commit()
    assert compute_pending(session).skipped == 1 and results(session, sub) == []


def test_late_penalty_policy(session, tmp_path):
    a, sub = setup(session, tmp_path, late_policy=LatePolicy.PENALTY, deadline=NOW,
                   received=NOW + timedelta(hours=3))
    run_tests(session, sub, tmp_path)
    compute_pending(session)
    row = results(session, sub)[0]
    assert row.score == 90.0 and row.result_json["penalty_percent"] == 10.0


def test_uncounted_late_submission_is_not_graded(session, tmp_path):
    a, sub = setup(session, tmp_path, late_policy=LatePolicy.REJECT, deadline=NOW,
                   received=NOW + timedelta(hours=3))
    run_tests(session, sub, tmp_path)
    assert sub.is_counted is False
    s = compute_pending(session)
    assert (s.computed, s.skipped) == (0, 0) and results(session, sub) == []


# ---------------------------------------------------------------- решения преподавателя
def test_teacher_decisions(session, tmp_path):
    a, sub = setup(session, tmp_path)
    try:
        apply_teacher_grade(session, sub, a, "approve", None, None)
    except GradingError:
        pass
    else:
        raise AssertionError("нельзя подтвердить несуществующую автооценку")

    run_tests(session, sub, tmp_path, HALF)
    compute_pending(session)
    apply_teacher_grade(session, sub, a, "approve", None, "ок")
    f = final_grade(grade_rows(session, sub.id))
    assert (f.score, f.state) == (50.0, "approved")

    apply_teacher_grade(session, sub, a, "override", 77.5, "Засчитываю частично")
    f = final_grade(grade_rows(session, sub.id))
    assert (f.score, f.state) == (77.5, "overridden")

    apply_teacher_grade(session, sub, a, "reject", None, "Не его работа")
    f = final_grade(grade_rows(session, sub.id))
    assert (f.score, f.state) == (None, "rejected")


def test_override_validation(session, tmp_path):
    a, sub = setup(session, tmp_path)
    for decision, score in (("override", None), ("override", -1), ("override", 100.1), ("???", 5)):
        try:
            apply_teacher_grade(session, sub, a, decision, score, None)
        except GradingError:
            continue
        raise AssertionError(f"ожидалась GradingError для {decision} {score}")
    assert results(session, sub) == []


def test_teacher_decision_survives_new_test_run_and_marks_auto_stale(session, tmp_path):
    a, sub = setup(session, tmp_path)
    run_tests(session, sub, tmp_path, HALF)
    compute_pending(session)
    apply_teacher_grade(session, sub, a, "override", 80.0, None)
    run_tests(session, sub, tmp_path)  # результат тестов изменился
    compute_pending(session)
    f = final_grade(grade_rows(session, sub.id))
    assert (f.score, f.state, f.stale_auto) == (80.0, "overridden", True)


# ---------------------------------------------------------------- ведомость
def test_gradebook_rows_and_summary(session, tmp_path):
    a, sub = setup(session, tmp_path, with_petr=True)
    run_tests(session, sub, tmp_path)
    compute_pending(session)
    session.add(IntegrityReview(submission_id=sub.id, status=IntegrityReviewStatus.PENDING))
    session.commit()

    rows, summary = build_gradebook(session, a)
    ivan, petr = rows  # по алфавиту: Иван, Пётр
    assert (ivan["full_name"], ivan["attempts"], ivan["final_score"]) == ("Иван Иванов", 1, 100.0)
    assert (ivan["tests_passed"], ivan["tests_total"], ivan["grade_state"]) == (1, 1, "auto")
    assert ivan["integrity_state"] == "pending"
    assert (petr["status_label"], petr["attempts"], petr["final_score"]) == ("нет сдачи", 0, None)
    assert (summary["students"], summary["submitted"], summary["integrity_pending"]) == (2, 1, 1)
    assert summary["average_final"] == 100.0

    apply_teacher_grade(session, sub, a, "override", 60.0, None)
    rows, summary = build_gradebook(session, a)
    assert rows[0]["final_score"] == 60.0 and rows[0]["grade_state"] == "overridden"
    assert rows[0]["auto_score"] == 100.0 and summary["average_final"] == 60.0


def test_gradebook_marks_rejected_late_submission(session, tmp_path):
    a, sub = setup(session, tmp_path, late_policy=LatePolicy.REJECT, deadline=NOW,
                   received=NOW + timedelta(hours=3))
    rows, _ = build_gradebook(session, a)
    assert rows[0]["status_label"] == "late_rejected" and rows[0]["final_score"] is None


# ---------------------------------------------------------------- хранение данных
LATER = datetime(2027, 6, 1, tzinfo=UTC)


def test_retention_dry_run_changes_nothing(session, tmp_path):
    store = tmp_path / "s"
    a, sub = setup(session, store)
    s = run_retention(session, store, older_than_days=30, dry_run=True, now=LATER)
    assert (s.dry_run, s.submissions, s.attachments_deleted) == (True, 1, 1)
    att = session.scalar(select(Attachment))
    assert (store / att.storage_path).exists()
    assert session.scalar(select(Email)).sender == IVAN


def test_retention_purges_old_data_but_keeps_grades(session, tmp_path):
    store = tmp_path / "s"
    a, sub = setup(session, store)
    run_tests(session, sub, store, HALF)
    compute_pending(session)
    analyze_pending(session, store, IntegrityConfig())
    att = session.scalar(select(Attachment))
    path = store / att.storage_path
    assert path.exists() and session.scalars(select(SubmissionFingerprint)).all()

    s = run_retention(session, store, older_than_days=30, dry_run=False, now=LATER)
    assert (s.submissions, s.attachments_deleted, s.emails_anonymized) == (1, 1, 1)
    assert s.files_deleted >= 1 and not path.exists()
    assert session.scalars(select(Attachment)).all() == []
    assert session.scalars(select(SubmissionFingerprint)).all() == []
    email = session.scalar(select(Email))
    assert email.sender == "[удалено]" and email.subject is None
    assert session.scalar(select(SandboxRun)).output_tail is None
    assert len(results(session, sub)) == 1  # оценка сохранена
    assert session.scalars(select(RetentionLog)).all()[0].action == "purged"

    again = run_retention(session, store, older_than_days=30, dry_run=False, now=LATER)
    assert again.submissions == 0  # повтор безопасен


def test_retention_keeps_recent_submissions(session, tmp_path):
    store = tmp_path / "s"
    setup(session, store)
    s = run_retention(session, store, older_than_days=30, dry_run=False, now=NOW + timedelta(days=10))
    assert s.submissions == 0 and session.scalars(select(Attachment)).all()


def test_retention_validates_period_and_never_leaves_storage(session, tmp_path):
    store = tmp_path / "s"
    setup(session, store)
    try:
        run_retention(session, store, older_than_days=10)
    except ValueError:
        pass
    else:
        raise AssertionError("слишком короткий срок должен отклоняться")

    outside = tmp_path / "outside.txt"
    outside.write_text("не трогать")
    att = session.scalar(select(Attachment))
    att.storage_path = "../outside.txt"
    session.commit()
    run_retention(session, store, older_than_days=30, dry_run=False, now=LATER)
    assert outside.exists()
