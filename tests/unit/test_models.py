from datetime import UTC, datetime

import pytest
from sqlalchemy.exc import IntegrityError

from app.database.models import (
    Assignment,
    Email,
    Enrollment,
    Group,
    Student,
    Submission,
)
from app.database.models.enums import CountedAttemptPolicy, LatePolicy

NOW = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)


def make_student(email="ivan@example.com", name="Иван Иванов"):
    return Student(full_name=name, email=email)


def test_email_is_normalized():
    s = make_student(email="  Ivan@Example.COM ")
    assert s.email == "Ivan@Example.COM"
    assert s.email_normalized == "ivan@example.com"


def test_student_email_unique_ignoring_case_and_spaces(session):
    session.add(make_student("ivan@example.com"))
    session.commit()
    session.add(make_student("  IVAN@example.com "))
    with pytest.raises(IntegrityError):
        session.commit()


def test_student_in_multiple_groups_but_not_twice_in_same(session):
    st, g1, g2 = make_student(), Group(name="ИВТ-22"), Group(name="ПИ-21")
    session.add_all([st, g1, g2])
    session.commit()
    session.add_all([Enrollment(student_id=st.id, group_id=g1.id),
                     Enrollment(student_id=st.id, group_id=g2.id)])
    session.commit()  # две группы — допустимо
    session.add(Enrollment(student_id=st.id, group_id=g1.id))
    with pytest.raises(IntegrityError):
        session.commit()


def test_email_message_id_unique_per_provider(session):
    def mk(provider, mid):
        return Email(provider=provider, external_message_id=mid, sender="a@b.c", received_at=NOW)

    session.add_all([mk("gmail", "m1"), mk("outlook", "m1")])
    session.commit()  # другой провайдер — можно
    session.add(mk("gmail", "m1"))
    with pytest.raises(IntegrityError):
        session.commit()


def test_attempt_no_unique_per_student_and_assignment(session):
    st, g = make_student(), Group(name="ИВТ-22")
    session.add_all([st, g])
    session.commit()
    a = Assignment(title="LAB-01", group_id=g.id)
    session.add(a)
    session.commit()
    session.add(Submission(student_id=st.id, assignment_id=a.id, attempt_no=1, submitted_at=NOW))
    session.commit()
    session.add(Submission(student_id=st.id, assignment_id=a.id, attempt_no=2, submitted_at=NOW))
    session.commit()  # другая попытка — можно
    session.add(Submission(student_id=st.id, assignment_id=a.id, attempt_no=2, submitted_at=NOW))
    with pytest.raises(IntegrityError):
        session.commit()


def test_assignment_defaults_are_as_documented(session):
    g = Group(name="ИВТ-22")
    session.add(g)
    session.commit()
    a = Assignment(title="LAB-01", group_id=g.id)
    session.add(a)
    session.commit()
    assert a.late_policy == LatePolicy.ACCEPT_FLAG
    assert a.counted_attempt_policy == CountedAttemptPolicy.LAST_ON_TIME
    assert a.grace_minutes == 0
    assert a.deadline_tz == "UTC"
