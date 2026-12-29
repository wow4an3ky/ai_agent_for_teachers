"""Оценки: автооценка по тестам, решения преподавателя, ведомость."""

import logging
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import (
    Assignment,
    Enrollment,
    EvaluationResult,
    IntegrityReview,
    IntegritySignal,
    SandboxRun,
    Student,
    Submission,
)
from app.database.models.enums import ReviewStatus, SubmissionStatus
from app.integrity.levels import Level
from app.services.grading_rules import GradeRow, compute_auto_score, final_grade

log = logging.getLogger(__name__)
AUTO, TEACHER = "auto", "teacher"


class GradingError(Exception):
    """Ошибка, понятная пользователю."""


def latest_run(db: Session, submission_id: int) -> SandboxRun | None:
    return db.scalar(select(SandboxRun).where(SandboxRun.submission_id == submission_id)
                     .order_by(SandboxRun.id.desc()))


def grade_rows(db: Session, submission_id: int) -> list[GradeRow]:
    rows = db.scalars(select(EvaluationResult).where(
        EvaluationResult.submission_id == submission_id).order_by(EvaluationResult.id)).all()
    return [GradeRow(r.id, (r.result_json or {}).get("source", AUTO), r.score,
                     r.review_status.value, (r.result_json or {}).get("decision")) for r in rows]


def compute_auto(db: Session, submission: Submission, assignment: Assignment,
                 force: bool = False) -> EvaluationResult | None:
    """Создаёт автооценку по последнему запуску тестов. Повтор без изменений ничего не делает."""
    run = latest_run(db, submission.id)
    if run is None and not assignment.tests_path:
        return None
    result = compute_auto_score(
        max_score=assignment.max_score or 100.0,
        run_status=run.status.value if run else None,
        passed=run.passed if run else 0, failed=run.failed if run else 0,
        errors=run.errors if run else 0,
        is_late=submission.is_late, late_minutes=submission.late_minutes,
        late_policy=assignment.late_policy.value,
        penalty_per_day=assignment.late_penalty_percent_per_day
        if assignment.late_penalty_percent_per_day is not None else 10.0,
    )
    last_auto = None
    for row in db.scalars(select(EvaluationResult).where(
            EvaluationResult.submission_id == submission.id).order_by(EvaluationResult.id.desc())):
        if (row.result_json or {}).get("source", AUTO) == AUTO:
            last_auto = row
            break
    run_id = run.id if run else None
    if (not force and last_auto is not None
            and (last_auto.result_json or {}).get("sandbox_run_id") == run_id
            and last_auto.score == result.score):
        return last_auto
    row = EvaluationResult(
        submission_id=submission.id, score=result.score,
        review_status=ReviewStatus.NEEDS_TEACHER_REVIEW,
        result_json={"source": AUTO, "sandbox_run_id": run_id, "ratio": result.ratio,
                     "penalty_percent": result.penalty_percent, "note": result.note,
                     "max_score": assignment.max_score,
                     "tests": {"status": run.status.value, "passed": run.passed,
                               "total": run.total} if run else None},
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


@dataclass
class ComputeSummary:
    computed: int = 0
    unchanged: int = 0
    skipped: int = 0


def compute_pending(db: Session, *, assignment_id: int | None = None, force: bool = False,
                    limit: int = 500) -> ComputeSummary:
    """Считает автооценки для засчитываемых сдач. Не засчитанные попытки не оцениваются."""
    query = select(Submission).where(
        Submission.is_counted.is_(True), Submission.status == SubmissionStatus.REGISTERED,
        Submission.assignment_id.is_not(None))
    if assignment_id is not None:
        query = query.where(Submission.assignment_id == assignment_id)
    summary = ComputeSummary()
    for sub in db.scalars(query.order_by(Submission.id).limit(limit)).all():
        assignment = db.get(Assignment, sub.assignment_id)
        before = db.scalar(select(EvaluationResult.id).where(
            EvaluationResult.submission_id == sub.id).order_by(EvaluationResult.id.desc()))
        row = compute_auto(db, sub, assignment, force)
        if row is None:
            summary.skipped += 1
        elif row.id != before:
            summary.computed += 1
        else:
            summary.unchanged += 1
    return summary


def apply_teacher_grade(db: Session, submission: Submission, assignment: Assignment,
                        decision: str, score: float | None, comment: str | None) -> EvaluationResult:
    """decision: approve (принять автооценку), override (поставить свой балл), reject (не засчитать)."""
    auto_id = None
    if decision == "approve":
        auto = next((r for r in reversed(grade_rows(db, submission.id)) if r.source == AUTO), None)
        if auto is None or auto.score is None:
            raise GradingError("Нет автооценки, которую можно подтвердить: поставьте балл вручную")
        score, auto_id = auto.score, auto.id
        status = ReviewStatus.APPROVED
    elif decision == "override":
        if score is None:
            raise GradingError("Для decision=override нужен score")
        limit = assignment.max_score or 100.0
        if not 0 <= score <= limit:
            raise GradingError(f"Балл должен быть от 0 до {limit:g}")
        status = ReviewStatus.APPROVED
    elif decision == "reject":
        score, status = None, ReviewStatus.REJECTED
    else:
        raise GradingError("decision: approve, override или reject")
    row = EvaluationResult(
        submission_id=submission.id, score=score, review_status=status,
        result_json={"source": TEACHER, "decision": decision, "comment": comment,
                     "based_on_auto_id": auto_id},
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


# ---------------------------------------------------------------- ведомость
def _status_label(focus: Submission | None, assignment: Assignment) -> str:
    if focus is None:
        return "нет сдачи"
    if (focus.status == SubmissionStatus.REGISTERED and not focus.is_counted and focus.is_late
            and assignment.late_policy.value == "reject"):
        return "late_rejected"
    return focus.status.value


def build_gradebook(db: Session, assignment: Assignment) -> tuple[list[dict], dict]:
    now = datetime.now(UTC)
    enrollments = db.scalars(select(Enrollment).where(Enrollment.group_id == assignment.group_id)).all()

    def active(e: Enrollment) -> bool:
        if e.active_to is None:
            return True
        end = e.active_to if e.active_to.tzinfo else e.active_to.replace(tzinfo=UTC)
        return end >= now

    student_ids = [e.student_id for e in enrollments if active(e)]
    students = db.scalars(select(Student).where(Student.id.in_(student_ids or [0]))
                          .order_by(Student.full_name)).all()
    by_student: dict[int, list[Submission]] = defaultdict(list)
    for sub in db.scalars(select(Submission).where(
            Submission.assignment_id == assignment.id).order_by(Submission.id)):
        by_student[sub.student_id].append(sub)

    rows: list[dict] = []
    for st in students:
        subs = by_student.get(st.id, [])
        focus = next((s for s in subs if s.is_counted), None) or (subs[-1] if subs else None)
        row = {"student_id": st.id, "full_name": st.full_name, "email": st.email,
               "attempts": len(subs), "submission_id": focus.id if focus else None,
               "status_label": _status_label(focus, assignment),
               "is_late": bool(focus and focus.is_late),
               "late_minutes": focus.late_minutes if focus and focus.is_late else None,
               "tests_status": None, "tests_passed": 0, "tests_total": 0,
               "auto_score": None, "grade_state": "none", "final_score": None,
               "stale_auto": False, "integrity_state": "none", "integrity_max_level": None}
        if focus:
            run = latest_run(db, focus.id)
            if run:
                row.update(tests_status=run.status.value, tests_passed=run.passed,
                           tests_total=run.total)
            grades = grade_rows(db, focus.id)
            auto = [g for g in grades if g.source == AUTO]
            row["auto_score"] = max(auto, key=lambda g: g.id).score if auto else None
            final = final_grade(grades)
            if focus.is_counted or final.source == TEACHER:
                row.update(final_score=final.score, grade_state=final.state,
                           stale_auto=final.stale_auto)
            review = db.scalar(select(IntegrityReview).where(
                IntegrityReview.submission_id == focus.id).order_by(IntegrityReview.id.desc()))
            if review:
                row["integrity_state"] = review.status.value
            levels = db.scalars(select(IntegritySignal.level).where(
                IntegritySignal.submission_id == focus.id)).all()
            if levels:
                row["integrity_max_level"] = max(levels, key=lambda lv: Level(lv).rank).value
        rows.append(row)

    finals = [r["final_score"] for r in rows if r["final_score"] is not None]
    summary = {
        "assignment_id": assignment.id, "students": len(rows),
        "submitted": sum(1 for r in rows if r["attempts"] > 0),
        "average_final": sum(finals) / len(finals) if finals else None,
        "integrity_pending": sum(1 for r in rows if r["integrity_state"] == "pending"),
    }
    return rows, summary
