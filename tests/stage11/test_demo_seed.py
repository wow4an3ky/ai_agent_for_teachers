from sqlalchemy import select

from app.core.config import get_settings
from app.database.models import (
    Assignment,
    Email,
    Group,
    IntegritySignal,
    SandboxRun,
    Student,
    Submission,
)
from app.database.models.enums import EmailProcessingStatus, SubmissionStatus
from app.demo.seed import DEMO_GROUP, DemoExists, reset_demo, seed_demo
from app.services.grading_service import build_gradebook
from tests.stage11.helpers import InProcessRunner


def seed(session, tmp_path):
    return seed_demo(session, tmp_path, runner=InProcessRunner(), settings=get_settings())


def rows_by_name(session, result):
    rows, summary = build_gradebook(session, session.get(Assignment, result.assignment_id))
    return {r["full_name"]: r for r in rows}, summary


def test_demo_covers_every_scenario(session, tmp_path):
    result = seed(session, tmp_path)
    assert result.pipeline.status == "ok"
    by, summary = rows_by_name(session, result)

    ivan = by["Иван Иванов"]
    assert (ivan["final_score"], ivan["tests_passed"], ivan["tests_total"]) == (100.0, 5, 5)
    assert ivan["integrity_state"] == "pending"
    assert by["Пётр Петров"]["integrity_state"] == "pending"  # копия помечена у обоих

    maria = by["Мария Сидорова"]
    assert (maria["attempts"], maria["final_score"], maria["tests_passed"]) == (2, 100.0, 5)

    oleg = by["Олег Козлов"]
    assert oleg["is_late"] and oleg["late_minutes"] == 1800 and oleg["final_score"] == 80.0

    dmitry = by["Дмитрий Орлов"]
    assert dmitry["final_score"] == 100.0 and dmitry["integrity_state"] == "none"
    kinds = {s.signal_type for s in session.scalars(select(IntegritySignal).where(
        IntegritySignal.submission_id == dmitry["submission_id"]))}
    assert "generation_phrases" in kinds

    anna = by["Анна Белова"]
    assert (anna["status_label"], anna["attempts"], anna["final_score"]) == ("нет сдачи", 0, None)
    elena = by["Елена Громова"]
    assert (elena["status_label"], elena["final_score"]) == ("needs_identity_check", None)

    assert (summary["students"], summary["submitted"], summary["integrity_pending"]) == (7, 6, 2)


def test_demo_covers_side_scenarios(session, tmp_path):
    seed(session, tmp_path)
    statuses = [s.status for s in session.scalars(select(Submission))]
    assert statuses.count(SubmissionStatus.NEEDS_ASSIGNMENT) == 1  # Анна: нет кода в теме
    assert statuses.count(SubmissionStatus.NEEDS_IDENTITY_CHECK) == 1  # Елена: подмена отправителя
    unknown = [e for e in session.scalars(select(Email))
               if e.processing_status == EmailProcessingStatus.UNKNOWN_SENDER]
    assert len(unknown) == 1 and unknown[0].sender == "stranger@other.org"
    assert len(session.scalars(select(SandboxRun)).all()) == 6  # тесты только у принятых сдач


def test_seed_twice_needs_reset_and_reset_removes_only_demo_data(session, tmp_path):
    other = Group(name="Настоящая группа")
    session.add(other)
    session.add(Student(full_name="Реальный Студент", email="real@university.edu"))
    session.commit()

    seed(session, tmp_path)
    try:
        seed(session, tmp_path)
    except DemoExists:
        pass
    else:
        raise AssertionError("повторное создание без reset должно отклоняться")

    removed = reset_demo(session, tmp_path)
    assert removed >= 7
    assert session.scalar(select(Group).where(Group.name == DEMO_GROUP)) is None
    assert session.scalars(select(Submission)).all() == []
    assert session.scalars(select(Email)).all() == []
    names = {s.full_name for s in session.scalars(select(Student))}
    assert names == {"Реальный Студент"}  # чужие данные не тронуты
    assert session.scalar(select(Group).where(Group.name == "Настоящая группа")) is not None

    seed(session, tmp_path)  # после reset создаётся снова
    assert len(session.scalars(select(Submission)).all()) == 8
