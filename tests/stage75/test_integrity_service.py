from sqlalchemy import select

from app.database.models import (
    Assignment,
    Enrollment,
    Group,
    IntegrityReview,
    IntegritySignal,
    SimilarityFinding,
    Student,
    StyleProfile,
    Submission,
    SubmissionFingerprint,
)
from app.database.models.enums import IntegrityReviewStatus, SubmissionStatus
from app.integrity.config import IntegrityConfig
from app.integrity.levels import Level
from app.integrity.style import style_features
from app.services.extraction.pending import extract_pending
from app.services.integrity_service import (
    analyze_pending,
    create_oral_defense,
    store_starter,
)
from tests.stage5.helpers import NOW
from tests.stage6.builders import make_docx
from tests.stage75.helpers import FakeGmail, add_student, make_world, submit
from tests.stage75.samples import (
    ORIGINAL,
    RENAMED,
    SOLUTION_A,
    SOLUTION_B,
    STARTER,
    TEXT_A,
    UNRELATED,
    style_fancy,
    style_plain,
)

CAPPED = IntegrityConfig()
ENABLED = IntegrityConfig(high_levels_enabled=True)
IVAN, PETR = "ivan@example.com", "petr@example.com"


def two_students(session):
    w = make_world(session)
    petr = add_student(session, w.group.id, PETR)
    return w, petr


def py(source: str) -> dict:
    return {"lab1.py": source.encode("utf-8")}


def signals_of(session, submission_id, kind=None):
    rows = session.scalars(select(IntegritySignal).where(
        IntegritySignal.submission_id == submission_id)).all()
    return [s for s in rows if kind is None or s.signal_type == kind]


def sub_of(session, email):
    student = session.scalar(select(Student).where(Student.email_normalized == email))
    return session.scalars(select(Submission).where(
        Submission.student_id == student.id).order_by(Submission.id)).all()[-1]


def run(session, tmp_path, cfg=CAPPED, **kw):
    return analyze_pending(session, tmp_path, cfg, **kw)


# ---------------------------------------------------------------- сходство
def test_renamed_copy_is_found_and_levels_are_capped_by_default(session, tmp_path):
    two_students(session)
    gmail = FakeGmail()
    submit(session, tmp_path, gmail, "m1", IVAN, py(ORIGINAL))
    submit(session, tmp_path, gmail, "m2", PETR, py(RENAMED))

    summary = run(session, tmp_path)
    assert summary.analyzed == 2 and summary.failed_submission_ids == []

    findings = session.scalars(select(SimilarityFinding)).all()
    assert len(findings) == 1 and findings[0].method == "ast_winnowing"
    assert findings[0].score >= 0.95
    for email in (IVAN, PETR):  # сигнал виден у обеих работ
        sig = signals_of(session, sub_of(session, email).id, "peer_similarity_code")[0]
        assert sig.level == Level.LOW
        assert sig.evidence_json["uncapped_level"] == "high"
        assert "ограничен" in sig.explanation
    assert session.scalars(select(IntegrityReview)).all() == []  # без калибровки флагов нет


def test_with_levels_enabled_both_submissions_are_flagged(session, tmp_path):
    two_students(session)
    gmail = FakeGmail()
    submit(session, tmp_path, gmail, "m1", IVAN, py(ORIGINAL))
    submit(session, tmp_path, gmail, "m2", PETR, py(RENAMED))
    run(session, tmp_path, ENABLED)

    for email in (IVAN, PETR):
        sub = sub_of(session, email)
        sig = signals_of(session, sub.id, "peer_similarity_code")[0]
        assert sig.level == Level.HIGH and "uncapped_level" not in sig.evidence_json
        assert sig.evidence_json["ranges_this"] and sig.evidence_json["ranges_other"]
    reviews = session.scalars(select(IntegrityReview)).all()
    assert len(reviews) == 2 and all(r.status == IntegrityReviewStatus.PENDING for r in reviews)


def test_unrelated_work_has_no_similarity(session, tmp_path):
    two_students(session)
    gmail = FakeGmail()
    submit(session, tmp_path, gmail, "m1", IVAN, py(ORIGINAL))
    submit(session, tmp_path, gmail, "m2", PETR, py(UNRELATED))
    run(session, tmp_path, ENABLED)
    assert session.scalars(select(SimilarityFinding)).all() == []
    assert session.scalars(select(IntegrityReview)).all() == []


def test_same_student_attempts_are_not_compared(session, tmp_path):
    make_world(session)
    gmail = FakeGmail()
    submit(session, tmp_path, gmail, "m1", IVAN, py(ORIGINAL))
    submit(session, tmp_path, gmail, "m2", IVAN, py(ORIGINAL))
    run(session, tmp_path, ENABLED)
    assert session.scalars(select(SimilarityFinding)).all() == []


def test_starter_code_is_excluded_and_reanalysis_replaces_results(session, tmp_path):
    w, _ = two_students(session)
    gmail = FakeGmail()
    submit(session, tmp_path, gmail, "m1", IVAN, py(SOLUTION_A))
    submit(session, tmp_path, gmail, "m2", PETR, py(SOLUTION_B))
    run(session, tmp_path)
    assert len(session.scalars(select(SimilarityFinding)).all()) == 1  # общий шаблон «похож»

    store_starter(session, session.scalar(select(Assignment)), "starter.py",
                  STARTER.encode(), tmp_path)
    run(session, tmp_path, force=True)
    assert session.scalars(select(SimilarityFinding)).all() == []
    assert session.scalars(select(IntegritySignal).where(
        IntegritySignal.signal_type.like("peer_similarity%"))).all() == []


def test_archive_of_other_group_with_same_assignment_code(session, tmp_path):
    w, _ = two_students(session)
    old_group = Group(name="ИВТ-21 (прошлый год)")
    session.add(old_group)
    session.flush()
    olga = add_student(session, old_group.id, "olga@example.com", "Ольга")
    old_assignment = Assignment(code="LAB-01", title="Лаба 1 (старая)", group_id=old_group.id)
    session.add(old_assignment)
    session.commit()

    gmail = FakeGmail()
    submit(session, tmp_path, gmail, "m1", "olga@example.com", py(ORIGINAL))
    submit(session, tmp_path, gmail, "m2", IVAN, py(RENAMED))
    run(session, tmp_path)

    sig = signals_of(session, sub_of(session, IVAN).id, "peer_similarity_code")[0]
    assert sig.evidence_json["same_assignment"] is False
    assert sig.evidence_json["other_assignment_id"] == old_assignment.id
    assert sig.evidence_json["other_student_id"] == olga.id


def test_reanalysis_is_idempotent(session, tmp_path):
    two_students(session)
    gmail = FakeGmail()
    submit(session, tmp_path, gmail, "m1", IVAN, py(ORIGINAL))
    submit(session, tmp_path, gmail, "m2", PETR, py(RENAMED))
    run(session, tmp_path, ENABLED)

    def counts():
        return (len(session.scalars(select(SimilarityFinding)).all()),
                len(session.scalars(select(IntegritySignal)).all()),
                len(session.scalars(select(IntegrityReview)).all()),
                len(session.scalars(select(SubmissionFingerprint)).all()))

    before = counts()
    run(session, tmp_path, ENABLED, force=True)
    run(session, tmp_path, ENABLED, force=True)
    assert counts() == before


def test_teacher_decision_survives_reanalysis(session, tmp_path):
    two_students(session)
    gmail = FakeGmail()
    submit(session, tmp_path, gmail, "m1", IVAN, py(ORIGINAL))
    submit(session, tmp_path, gmail, "m2", PETR, py(RENAMED))
    run(session, tmp_path, ENABLED)
    review = session.scalars(select(IntegrityReview)).first()
    review.status = IntegrityReviewStatus.DISMISSED
    review.comment = "Общий источник из учебника"
    session.commit()
    run(session, tmp_path, ENABLED, force=True)
    kept = session.get(IntegrityReview, review.id)
    assert kept.status == IntegrityReviewStatus.DISMISSED and kept.comment


def test_analysis_runs_once_and_only_for_registered(session, tmp_path):
    make_world(session)
    gmail = FakeGmail()
    submit(session, tmp_path, gmail, "m1", IVAN, py(ORIGINAL))
    assert run(session, tmp_path).analyzed == 1
    assert run(session, tmp_path).analyzed == 0
    assert sub_of(session, IVAN).integrity_analyzed_at is not None
    sub = sub_of(session, IVAN)
    sub.status = SubmissionStatus.INCOMPLETE
    session.commit()
    assert run(session, tmp_path, force=True).analyzed == 0


# ---------------------------------------------------------------- остальные детекторы
def test_generation_phrase_signal_respects_level_cap(session, tmp_path):
    make_world(session)
    gmail = FakeGmail()
    submit(session, tmp_path, gmail, "m1", IVAN, py("# Here's the code you asked for\n" + ORIGINAL))
    run(session, tmp_path, CAPPED)
    sig = signals_of(session, sub_of(session, IVAN).id, "generation_phrases")[0]
    assert sig.level == Level.LOW and sig.evidence_json["uncapped_level"] == "medium"
    run(session, tmp_path, ENABLED, force=True)
    sig = signals_of(session, sub_of(session, IVAN).id, "generation_phrases")[0]
    assert sig.level == Level.MEDIUM
    assert session.scalars(select(IntegrityReview)).all() == []  # один сигнал — не флаг


def test_imports_outside_course_signal(session, tmp_path):
    w = make_world(session)
    a = session.scalar(select(Assignment))
    a.allowed_imports_json = ["math"]
    session.commit()
    gmail = FakeGmail()
    submit(session, tmp_path, gmail, "m1", IVAN, py("import numpy\nimport os\n" + ORIGINAL))
    run(session, tmp_path)
    sig = signals_of(session, sub_of(session, IVAN).id, "imports_outside_course")[0]
    assert [m["module"] for m in sig.evidence_json["modules"]] == ["numpy"]


def test_docx_short_editing_time_signal_from_extracted_metadata(session, tmp_path):
    make_world(session)
    gmail = FakeGmail()
    docx = make_docx(["слово " * 500], editing_minutes=1, revision=1)
    submit(session, tmp_path, gmail, "m1", IVAN, {"report.docx": docx})
    extract_pending(session, tmp_path)
    run(session, tmp_path)
    sigs = signals_of(session, sub_of(session, IVAN).id, "docx_short_editing_time")
    assert len(sigs) == 1 and sigs[0].level == Level.LOW


def test_text_similarity_between_reports(session, tmp_path):
    two_students(session)
    gmail = FakeGmail()
    submit(session, tmp_path, gmail, "m1", IVAN, {"report.docx": make_docx([TEXT_A])})
    submit(session, tmp_path, gmail, "m2", PETR,
           {"report.docx": make_docx(["Моё введение. " + TEXT_A + " Моё заключение."])})
    extract_pending(session, tmp_path)
    run(session, tmp_path, ENABLED)
    findings = session.scalars(select(SimilarityFinding)).all()
    assert [f.method for f in findings] == ["text_winnowing"] and findings[0].score >= 0.9
    assert signals_of(session, sub_of(session, PETR).id, "peer_similarity_text")


def test_style_drift_against_previous_assignments(session, tmp_path):
    w = make_world(session)
    student_id = w.student.id
    for i in range(3):  # три прошлые работы в «простом» стиле
        a = Assignment(code=f"OLD-{i}", title=f"Старая {i}", group_id=w.group.id)
        session.add(a)
        session.flush()
        sub = Submission(student_id=student_id, assignment_id=a.id, attempt_no=1,
                         status=SubmissionStatus.REGISTERED, submitted_at=NOW)
        session.add(sub)
        session.flush()
        session.add(SubmissionFingerprint(
            submission_id=sub.id, kind="code", items_json=[], token_count=0,
            features_json=style_features({"a.py": style_plain(i)})))
    session.commit()

    gmail = FakeGmail()
    submit(session, tmp_path, gmail, "m1", IVAN, py(style_fancy(9)))
    current = sub_of(session, IVAN)
    run(session, tmp_path, submission_id=current.id)

    sig = signals_of(session, current.id, "style_drift")[0]
    assert len(sig.evidence_json["features"]) >= 2 and sig.evidence_json["history_size"] == 3
    profile = session.scalar(select(StyleProfile).where(StyleProfile.student_id == student_id))
    assert profile.based_on_n == 4 and "ident_len_mean" in profile.features_json["mean"]


# ---------------------------------------------------------------- устная защита
def test_oral_defense_questions_reference_the_students_code(session, tmp_path):
    make_world(session)
    gmail = FakeGmail()
    submit(session, tmp_path, gmail, "m1", IVAN, py(ORIGINAL))
    check = create_oral_defense(session, sub_of(session, IVAN), tmp_path)
    qs = check.questions_json
    assert 3 <= len(qs) <= 5 and check.outcome is None
    assert any(q["file"] == "lab1.py" and q["lines"] for q in qs)
