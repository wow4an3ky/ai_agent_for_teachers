"""Демонстрационные данные: группа, студенты, задание с тестами и семь типичных ситуаций.

Всё проходит через настоящий конвейер (письма -> сдачи -> тесты -> добросовестность -> оценки),
поэтому демо заодно проверяет, что система работает целиком.
"""

import shutil
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.database.models import (
    Assignment,
    Attachment,
    Email,
    Enrollment,
    EvaluationResult,
    Group,
    IntegrityReview,
    IntegritySignal,
    OralDefenseCheck,
    ProcessingEvent,
    SandboxRun,
    SimilarityFinding,
    Student,
    StyleProfile,
    Submission,
    SubmissionFingerprint,
)
from app.database.models.enums import LatePolicy
from app.demo import solutions as sol
from app.demo.fake_gmail import DemoGmail, failed_auth, good_auth
from app.integrity.config import IntegrityConfig
from app.services.pipeline import PipelineResult, run_pipeline
from app.services.sandbox_service import store_tests

DEMO_GROUP = "ДЕМО-1"
DOMAIN = "demo.example"
ASSIGNMENT_CODE = "LAB-01"
MSG_PREFIX = "demo-"

STUDENTS = [
    ("Иван Иванов", "ivan"), ("Пётр Петров", "petr"), ("Мария Сидорова", "maria"),
    ("Олег Козлов", "oleg"), ("Дмитрий Орлов", "dmitry"), ("Анна Белова", "anna"),
    ("Елена Громова", "elena"),
]


class DemoExists(Exception):
    """Демо-данные уже созданы (используйте --reset)."""


@dataclass
class SeedResult:
    group_id: int
    assignment_id: int
    pipeline: PipelineResult


def _email(slug: str) -> str:
    return f"{slug}@{DOMAIN}"


def _unlink(storage_dir: Path, rel: str | None) -> None:
    if not rel:
        return
    path = (storage_dir / rel).resolve()
    if storage_dir.resolve() in path.parents:
        path.unlink(missing_ok=True)


def reset_demo(db: Session, storage_dir: Path) -> int:
    """Удаляет только демо-данные (группа ДЕМО-1, письма demo-*). Возвращает число сдач."""
    group = db.scalar(select(Group).where(Group.name == DEMO_GROUP))
    students = db.scalars(select(Student).where(
        Student.email_normalized.like(f"%@{DOMAIN}"))).all()
    student_ids = [s.id for s in students]
    email_ids = list(db.scalars(select(Email.id).where(
        Email.external_message_id.like(f"{MSG_PREFIX}%"))))
    sub_ids = list(db.scalars(select(Submission.id).where(or_(
        Submission.student_id.in_(student_ids or [0]), Submission.email_id.in_(email_ids or [0])))))

    for att in db.scalars(select(Attachment).where(Attachment.submission_id.in_(sub_ids or [0]))):
        _unlink(storage_dir, att.storage_path)
        _unlink(storage_dir, att.extracted_text_path)
    for model in (SandboxRun, EvaluationResult, IntegrityReview, IntegritySignal,
                  OralDefenseCheck, SubmissionFingerprint, Attachment):
        db.execute(delete(model).where(model.submission_id.in_(sub_ids or [0])))
    db.execute(delete(ProcessingEvent).where(ProcessingEvent.submission_id.in_(sub_ids or [0])))
    db.execute(delete(SimilarityFinding).where(or_(
        SimilarityFinding.submission_a_id.in_(sub_ids or [0]),
        SimilarityFinding.submission_b_id.in_(sub_ids or [0]))))
    db.execute(delete(Submission).where(Submission.id.in_(sub_ids or [0])))
    db.execute(delete(Email).where(Email.id.in_(email_ids or [0])))
    db.execute(delete(StyleProfile).where(StyleProfile.student_id.in_(student_ids or [0])))
    db.execute(delete(Enrollment).where(Enrollment.student_id.in_(student_ids or [0])))
    if group:
        for a in db.scalars(select(Assignment).where(Assignment.group_id == group.id)):
            # папка целиком: в ней могут быть вложенные каталоги (например, __pycache__)
            shutil.rmtree(storage_dir / "tests" / str(a.id), ignore_errors=True)
            db.delete(a)
        db.flush()
    db.execute(delete(Student).where(Student.id.in_(student_ids or [0])))
    if group:
        db.delete(group)
    db.commit()
    return len(sub_ids)


def seed_demo(db: Session, storage_dir: Path, *, runner=None, settings: Settings | None = None,
              integrity_cfg: IntegrityConfig | None = None,
              now: datetime | None = None) -> SeedResult:
    if db.scalar(select(Group.id).where(Group.name == DEMO_GROUP)):
        raise DemoExists("Демо-данные уже созданы: запустите с --reset")
    settings = settings or get_settings()
    now = (now or datetime.now(UTC)).replace(microsecond=0)
    deadline = now - timedelta(days=4)

    group = Group(name=DEMO_GROUP, course="Программирование (демо)")
    db.add(group)
    db.flush()
    for full_name, slug in STUDENTS:
        student = Student(full_name=full_name, email=_email(slug))
        db.add(student)
        db.flush()
        db.add(Enrollment(student_id=student.id, group_id=group.id))
    assignment = Assignment(
        code=ASSIGNMENT_CODE, title="Лабораторная 1: учёт оценок", group_id=group.id,
        description="Реализуйте в lab1.py функции average, best_student, normalize, report.",
        deadline_utc=deadline, deadline_tz="Europe/Moscow", late_policy=LatePolicy.PENALTY,
        max_score=100.0, late_penalty_percent_per_day=10.0)
    db.add(assignment)
    db.commit()
    store_tests(db, assignment, sol.TESTS_SOURCE.encode("utf-8"), storage_dir)

    h = timedelta
    ok, bad = good_auth(DOMAIN), failed_auth(DOMAIN)
    gmail = DemoGmail()
    letters = [  # (id, отправитель, тема, файл, время, заголовок проверки)
        ("1", "ivan", "LAB-01 Иванов", sol.IVAN_OK, deadline - h(hours=20), ok),
        ("2", "maria", "LAB-01 Сидорова", sol.MARIA_PARTIAL, deadline - h(hours=30), ok),
        ("3", "petr", "LAB-01 Петров", sol.PETR_COPY, deadline - h(hours=6), ok),
        ("4", "maria", "LAB-01 Сидорова (исправила)", sol.MARIA_FIXED, deadline - h(hours=3), ok),
        ("5", "dmitry", "LAB-01 Орлов", sol.DMITRY_PHRASE, deadline - h(hours=1), ok),
        ("6", "oleg", "LAB-01 Козлов", sol.OLEG_LATE, deadline + h(hours=30), ok),
        ("7", "anna", "Моя работа", sol.MARIA_PARTIAL, deadline - h(hours=10), ok),
        ("8", "elena", "LAB-01 Громова", sol.OLEG_LATE, deadline - h(hours=2), bad),
    ]
    for msg, slug, subject, source, when, auth in letters:
        gmail.add(f"{MSG_PREFIX}{msg}", f"{slug.title()} <{_email(slug)}>", subject,
                  {"lab1.py": source}, when, auth)
    gmail.add(f"{MSG_PREFIX}9", "Незнакомец <stranger@other.org>", "LAB-01", {"lab1.py": sol.OLEG_LATE},
              deadline - h(hours=5), good_auth("other.org"))

    result = run_pipeline(
        db, storage_dir=storage_dir, gmail_client=gmail, runner=runner, settings=settings,
        integrity_cfg=integrity_cfg or IntegrityConfig(high_levels_enabled=True), trigger="demo")
    return SeedResult(group.id, assignment.id, result)
