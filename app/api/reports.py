from datetime import datetime
from html import escape

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel
from sqlalchemy import select

from app.api.deps import DbSession
from app.api.schemas import ORMModel
from app.database.models import (
    Assignment,
    EvaluationResult,
    Group,
    IntegrityReview,
    IntegritySignal,
    Student,
    Submission,
)
from app.database.models.enums import IntegrityReviewStatus, ReviewStatus
from app.integrity.levels import Level
from app.services.grading_rules import final_grade
from app.services.grading_service import (
    GradingError,
    apply_teacher_grade,
    build_gradebook,
    compute_pending,
    grade_rows,
)
from app.services.report_format import gradebook_csv, gradebook_html, page

router = APIRouter(tags=["reports"])
HTML_HEADERS = {"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'"}


# ---------------------------------------------------------------- схемы
class GradebookRowOut(BaseModel):
    student_id: int
    full_name: str
    email: str
    attempts: int
    submission_id: int | None
    status_label: str
    is_late: bool
    late_minutes: int | None
    tests_status: str | None
    tests_passed: int
    tests_total: int
    auto_score: float | None
    grade_state: str
    final_score: float | None
    stale_auto: bool
    integrity_state: str
    integrity_max_level: str | None


class GradebookSummaryOut(BaseModel):
    assignment_id: int
    students: int
    submitted: int
    average_final: float | None
    integrity_pending: int


class GradebookOut(BaseModel):
    assignment_id: int
    title: str
    group_id: int
    max_score: float
    rows: list[GradebookRowOut]
    summary: GradebookSummaryOut


class EvaluationOut(ORMModel):
    id: int
    score: float | None
    review_status: ReviewStatus
    result_json: dict | None
    created_at: datetime


class FinalOut(BaseModel):
    score: float | None
    source: str | None
    state: str
    stale_auto: bool


class GradeOut(BaseModel):
    submission_id: int
    max_score: float
    final: FinalOut
    results: list[EvaluationOut]


class GradeIn(BaseModel):
    decision: str  # approve | override | reject
    score: float | None = None
    comment: str | None = None


class ComputeOut(BaseModel):
    computed: int
    unchanged: int
    skipped: int


# ---------------------------------------------------------------- ведомость
def _assignment_or_404(db, assignment_id: int) -> Assignment:
    assignment = db.get(Assignment, assignment_id)
    if assignment is None:
        raise HTTPException(404, "Задание не найдено")
    return assignment


@router.get("/assignments/{assignment_id}/gradebook", response_model=GradebookOut)
def gradebook(assignment_id: int, db: DbSession):
    a = _assignment_or_404(db, assignment_id)
    rows, summary = build_gradebook(db, a)
    return GradebookOut(assignment_id=a.id, title=a.title, group_id=a.group_id,
                        max_score=a.max_score or 100.0, rows=rows, summary=summary)


@router.get("/assignments/{assignment_id}/gradebook.csv")
def gradebook_csv_endpoint(assignment_id: int, db: DbSession):
    a = _assignment_or_404(db, assignment_id)
    rows, _ = build_gradebook(db, a)
    # BOM и «;» — чтобы файл правильно открылся в русскоязычном Excel
    return Response(
        "\ufeff" + gradebook_csv(rows), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="gradebook_{a.id}.csv"'},
    )


# ---------------------------------------------------------------- HTML-страницы
@router.get("/reports", response_class=HTMLResponse)
def reports_index(db: DbSession):
    rows = db.execute(select(Assignment, Group).join(Group, Assignment.group_id == Group.id)
                      .order_by(Group.name, Assignment.id)).all()
    items = "".join(
        f"<tr><td>{escape(g.name)}</td><td>{escape(a.code or '')}</td>"
        f"<td><a href='/reports/assignments/{a.id}'>{escape(a.title)}</a></td></tr>"
        for a, g in rows) or "<tr><td colspan='3'>Заданий пока нет</td></tr>"
    body = ("<h1>Отчёты</h1><p><a href='/reports/review'>Работы, требующие проверки "
            "добросовестности</a></p><table><thead><tr><th>Группа</th><th>Код</th>"
            f"<th>Задание</th></tr></thead><tbody>{items}</tbody></table>")
    return HTMLResponse(page("Отчёты", body), headers=HTML_HEADERS)


@router.get("/reports/assignments/{assignment_id}", response_class=HTMLResponse)
def gradebook_page(assignment_id: int, db: DbSession):
    a = _assignment_or_404(db, assignment_id)
    group = db.get(Group, a.group_id)
    rows, summary = build_gradebook(db, a)
    return HTMLResponse(gradebook_html(a.title, group.name if group else "", rows, summary),
                        headers=HTML_HEADERS)


@router.get("/reports/review", response_class=HTMLResponse)
def review_page(db: DbSession):
    found = db.execute(
        select(IntegrityReview, Submission, Student)
        .join(Submission, IntegrityReview.submission_id == Submission.id)
        .join(Student, Submission.student_id == Student.id)
        .where(IntegrityReview.status == IntegrityReviewStatus.PENDING)
        .order_by(IntegrityReview.id)).all()
    rows = []
    for review, sub, student in found:
        title = ""
        if sub.assignment_id:
            a = db.get(Assignment, sub.assignment_id)
            title = a.title if a else ""
        levels = db.scalars(select(IntegritySignal.level).where(
            IntegritySignal.submission_id == sub.id)).all()
        top = max(levels, key=lambda lv: Level(lv).rank).value if levels else "—"
        rows.append(
            f"<tr><td>{sub.id}</td><td>{escape(student.full_name)}</td><td>{escape(title)}</td>"
            f"<td>{escape(top)}</td><td><a href='/integrity/submissions/{sub.id}'>отчёт</a></td></tr>")
    table = ("<table><thead><tr><th>Сдача</th><th>Студент</th><th>Задание</th>"
             f"<th>Макс. уровень</th><th></th></tr></thead><tbody>{''.join(rows)}</tbody></table>"
             ) if rows else "<p>Нет работ, ожидающих решения.</p>"
    body = ("<p><a href='/reports'>← отчёты</a></p><h1>Проверка добросовестности</h1>"
            "<p class='muted'>Сигналы — подсказки, а не доказательства. Решение принимает "
            f"преподаватель (POST /integrity/submissions/{{id}}/review).</p>{table}")
    return HTMLResponse(page("Добросовестность", body), headers=HTML_HEADERS)


# ---------------------------------------------------------------- оценки
@router.post("/grades/compute", response_model=ComputeOut)
def compute_grades(db: DbSession, assignment_id: int | None = None, force: bool = False,
                   limit: int = Query(500, ge=1, le=5000)):
    """Считает автооценки по результатам тестов для засчитываемых сдач."""
    s = compute_pending(db, assignment_id=assignment_id, force=force, limit=limit)
    return ComputeOut(computed=s.computed, unchanged=s.unchanged, skipped=s.skipped)


def _grade_out(db, submission: Submission) -> GradeOut:
    a = db.get(Assignment, submission.assignment_id) if submission.assignment_id else None
    final = final_grade(grade_rows(db, submission.id))
    results = db.scalars(select(EvaluationResult).where(
        EvaluationResult.submission_id == submission.id).order_by(EvaluationResult.id.desc())).all()
    return GradeOut(
        submission_id=submission.id, max_score=(a.max_score if a else 100.0) or 100.0,
        final=FinalOut(score=final.score, source=final.source, state=final.state,
                       stale_auto=final.stale_auto),
        results=[EvaluationOut(id=r.id, score=r.score, review_status=r.review_status,
                               result_json=r.result_json, created_at=r.created_at)
                 for r in results])


@router.get("/submissions/{submission_id}/grade", response_model=GradeOut)
def get_grade(submission_id: int, db: DbSession):
    sub = db.get(Submission, submission_id)
    if sub is None:
        raise HTTPException(404, "Сдача не найдена")
    return _grade_out(db, sub)


@router.put("/submissions/{submission_id}/grade", response_model=GradeOut)
def set_grade(submission_id: int, payload: GradeIn, db: DbSession):
    """Решение преподавателя: approve (принять автооценку), override (свой балл), reject."""
    sub = db.get(Submission, submission_id)
    if sub is None or sub.assignment_id is None:
        raise HTTPException(404, "Сдача не найдена или не привязана к заданию")
    assignment = db.get(Assignment, sub.assignment_id)
    try:
        apply_teacher_grade(db, sub, assignment, payload.decision, payload.score, payload.comment)
    except GradingError as exc:
        raise HTTPException(422, str(exc)) from exc
    return _grade_out(db, sub)
