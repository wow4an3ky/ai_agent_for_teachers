import hashlib
from datetime import timedelta

from sqlalchemy import select

from app.database.models import (
    Assignment,
    Attachment,
    Email,
    Enrollment,
    Group,
    ProcessingEvent,
    Submission,
)
from app.database.models.enums import (
    CountedAttemptPolicy,
    EmailAuthStatus,
    EmailProcessingStatus,
    LatePolicy,
    SubmissionStatus,
)
from app.services import submission_processing as sp
from app.services.submission_processing import process_pending
from tests.stage5.helpers import NOW, FakeGmail, add_email, make_world


def subs(session):
    return session.scalars(select(Submission).order_by(Submission.attempt_no)).all()


def test_happy_path_registers_submission_and_saves_file(session, tmp_path):
    make_world(session, deadline=NOW + timedelta(days=1))
    gmail = FakeGmail()
    gmail.add("m1")
    email = add_email(session, "m1")

    out = process_pending(session, gmail, tmp_path)

    assert [o.result for o in out] == ["processed"]
    sub = subs(session)[0]
    assert sub.status == SubmissionStatus.REGISTERED
    assert (sub.attempt_no, sub.is_counted, sub.is_late) == (1, True, False)
    att = session.scalar(select(Attachment))
    assert att.sha256 == hashlib.sha256(b"print('hi')").hexdigest()
    assert (tmp_path / att.storage_path).read_bytes() == b"print('hi')"
    assert session.get(Email, email.id).processing_status == EmailProcessingStatus.PROCESSED
    stages = {e.stage for e in session.scalars(select(ProcessingEvent))}
    assert {"identify_student", "verify_sender", "resolve_assignment", "deadline",
            "count_attempt"} <= stages


def test_second_attempt_replaces_first_as_counted(session, tmp_path):
    make_world(session)
    gmail = FakeGmail()
    for i, mid in enumerate(["m1", "m2"]):
        gmail.add(mid)
        add_email(session, mid, received_at=NOW + timedelta(minutes=i))
    process_pending(session, gmail, tmp_path)
    s = subs(session)
    assert [(x.attempt_no, x.is_counted) for x in s] == [(1, False), (2, True)]


def test_on_time_attempt_beats_later_late_attempt(session, tmp_path):
    make_world(session, deadline=NOW)
    gmail = FakeGmail()
    gmail.add("m1"); gmail.add("m2")
    add_email(session, "m1", received_at=NOW - timedelta(hours=1))
    add_email(session, "m2", received_at=NOW + timedelta(hours=2))
    process_pending(session, gmail, tmp_path)
    s = subs(session)
    assert [(x.is_late, x.late_minutes, x.is_counted) for x in s] == [
        (False, 0, True), (True, 120, False)]


def test_late_submission_with_reject_policy_is_saved_but_not_counted(session, tmp_path):
    make_world(session, deadline=NOW, late_policy=LatePolicy.REJECT)
    gmail = FakeGmail(); gmail.add("m1")
    add_email(session, "m1", received_at=NOW + timedelta(minutes=5))
    process_pending(session, gmail, tmp_path)
    s = subs(session)[0]
    assert (s.status, s.is_late, s.is_counted) == (SubmissionStatus.REGISTERED, True, False)


def test_late_submission_with_accept_flag_is_counted_when_only_one(session, tmp_path):
    make_world(session, deadline=NOW)
    gmail = FakeGmail(); gmail.add("m1")
    add_email(session, "m1", received_at=NOW + timedelta(minutes=5))
    process_pending(session, gmail, tmp_path)
    s = subs(session)[0]
    assert (s.is_late, s.late_minutes, s.is_counted) == (True, 5, True)


def test_grace_minutes(session, tmp_path):
    make_world(session, deadline=NOW, grace=15)
    gmail = FakeGmail(); gmail.add("m1")
    add_email(session, "m1", received_at=NOW + timedelta(minutes=10))
    process_pending(session, gmail, tmp_path)
    assert subs(session)[0].is_late is False


def test_first_policy(session, tmp_path):
    make_world(session, counted=CountedAttemptPolicy.FIRST)
    gmail = FakeGmail()
    for i, mid in enumerate(["m1", "m2"]):
        gmail.add(mid)
        add_email(session, mid, received_at=NOW + timedelta(minutes=i))
    process_pending(session, gmail, tmp_path)
    assert [(x.attempt_no, x.is_counted) for x in subs(session)] == [(1, True), (2, False)]


def test_unknown_sender_creates_no_submission(session, tmp_path):
    make_world(session)
    gmail = FakeGmail(); gmail.add("m1", sender="stranger@other.org")
    email = add_email(session, "m1", sender="stranger@other.org")
    out = process_pending(session, gmail, tmp_path)
    assert out[0].result == "unknown_sender"
    assert subs(session) == []
    assert session.get(Email, email.id).processing_status == EmailProcessingStatus.UNKNOWN_SENDER


def test_unverified_sender_needs_identity_check_and_is_not_counted(session, tmp_path):
    w = make_world(session)
    gmail = FakeGmail(); gmail.add("m1")
    add_email(session, "m1", auth=EmailAuthStatus.FAILED)
    process_pending(session, gmail, tmp_path)
    s = subs(session)[0]
    assert s.status == SubmissionStatus.NEEDS_IDENTITY_CHECK
    assert s.is_counted is False
    assert s.assignment_id == w.assignment.id


def test_subject_without_code_needs_assignment(session, tmp_path):
    make_world(session)
    gmail = FakeGmail(); gmail.add("m1", subject="Моя работа")
    add_email(session, "m1", subject="Моя работа")
    process_pending(session, gmail, tmp_path)
    s = subs(session)[0]
    assert (s.status, s.assignment_id, s.is_counted) == (SubmissionStatus.NEEDS_ASSIGNMENT, None, False)


def test_assignment_of_foreign_group_is_not_matched(session, tmp_path):
    make_world(session)
    other = Group(name="ПИ-21")
    session.add(other)
    session.flush()
    session.add(Assignment(code="LAB-02", title="Чужая", group_id=other.id))
    session.commit()
    gmail = FakeGmail(); gmail.add("m1", subject="LAB-02 Иванов")
    add_email(session, "m1", subject="LAB-02 Иванов")
    process_pending(session, gmail, tmp_path)
    assert subs(session)[0].status == SubmissionStatus.NEEDS_ASSIGNMENT


def test_same_code_in_two_student_groups_is_ambiguous(session, tmp_path):
    w = make_world(session)
    other = Group(name="ПИ-21")
    session.add(other)
    session.flush()
    session.add_all([Enrollment(student_id=w.student.id, group_id=other.id),
                     Assignment(code="LAB-01", title="Такая же", group_id=other.id)])
    session.commit()
    gmail = FakeGmail(); gmail.add("m1")
    add_email(session, "m1")
    process_pending(session, gmail, tmp_path)
    assert subs(session)[0].status == SubmissionStatus.NEEDS_ASSIGNMENT


def test_email_without_attachments_is_incomplete(session, tmp_path):
    make_world(session)
    gmail = FakeGmail(); gmail.add("m1", files={})
    add_email(session, "m1")
    process_pending(session, gmail, tmp_path)
    s = subs(session)[0]
    assert (s.status, s.is_counted) == (SubmissionStatus.INCOMPLETE, False)


def test_too_large_attachment_is_skipped(session, tmp_path):
    make_world(session)
    gmail = FakeGmail(); gmail.add("m1", files={"big.bin": b"x" * 11})
    add_email(session, "m1")
    process_pending(session, gmail, tmp_path, max_attachment_bytes=10)
    assert subs(session)[0].status == SubmissionStatus.INCOMPLETE
    assert session.scalar(select(Attachment)) is None
    reasons = [e.details_json.get("reason") for e in session.scalars(select(ProcessingEvent))]
    assert "too_large" in reasons


def test_download_failure_is_atomic_and_retryable(session, tmp_path):
    make_world(session)
    gmail = FakeGmail()
    gmail.add("m1", files={"a.py": b"A", "b.py": b"B"})
    gmail.broken_attachment_ids = {"m1-1"}
    email = add_email(session, "m1")

    out = process_pending(session, gmail, tmp_path)
    assert out[0].result == "failed"
    assert subs(session) == []
    assert session.get(Email, email.id).processing_status == EmailProcessingStatus.FAILED
    assert [p for p in tmp_path.rglob("*") if p.is_file()] == []  # частично записанное удалено

    assert process_pending(session, gmail, tmp_path) == []  # FAILED сам не берётся
    gmail.broken_attachment_ids = set()
    out = process_pending(session, gmail, tmp_path, retry_failed=True)
    assert out[0].result == "processed"
    assert len(subs(session)) == 1 and len(session.scalars(select(Attachment)).all()) == 2


def test_attempt_number_conflict_is_retried(session, tmp_path, monkeypatch):
    make_world(session)
    gmail = FakeGmail(); gmail.add("m1"); gmail.add("m2")
    add_email(session, "m1", received_at=NOW)
    add_email(session, "m2", received_at=NOW + timedelta(minutes=1))
    process_pending(session, gmail, tmp_path, limit=1)  # создаёт попытку 1

    original, calls = sp._next_attempt_no, []

    def stale_first(db, student_id, assignment_id):
        calls.append(1)
        return 1 if len(calls) == 1 else original(db, student_id, assignment_id)

    monkeypatch.setattr(sp, "_next_attempt_no", stale_first)
    process_pending(session, gmail, tmp_path)
    assert len(calls) == 2
    assert [s.attempt_no for s in subs(session)] == [1, 2]


def test_processed_emails_are_not_processed_twice(session, tmp_path):
    make_world(session)
    gmail = FakeGmail(); gmail.add("m1")
    add_email(session, "m1")
    assert len(process_pending(session, gmail, tmp_path)) == 1
    assert process_pending(session, gmail, tmp_path) == []
    assert len(subs(session)) == 1
