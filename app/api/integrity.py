import statistics
from datetime import UTC, datetime
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import DbSession
from app.api.schemas import AssignmentOut, ORMModel
from app.core.config import get_settings
from app.database.models import (
    Assignment,
    IntegrityReview,
    IntegritySignal,
    OralDefenseCheck,
    SimilarityFinding,
    Submission,
)
from app.database.models.enums import IntegrityReviewStatus
from app.integrity.levels import Level
from app.services.integrity_service import (
    DETECTOR_VERSION,
    analyze_pending,
    config_from_settings,
    create_oral_defense,
    store_starter,
)

router = APIRouter(tags=["integrity"])


# ---------------------------------------------------------------- схемы
class SignalOut(ORMModel):
    id: int
    signal_type: str
    level: Level
    score: float | None
    explanation: str | None
    limitations: str | None
    evidence_json: dict | list | None
    detector_version: str
    created_at: datetime


class FindingOut(ORMModel):
    id: int
    assignment_id: int
    submission_a_id: int
    submission_b_id: int
    method: str
    score: float
    matched_fragments_json: dict | list | None
    created_at: datetime


class ReviewOut(ORMModel):
    id: int
    submission_id: int
    status: IntegrityReviewStatus
    teacher_decision: str | None
    comment: str | None
    decided_by: str | None
    decided_at: datetime | None


class OralOut(ORMModel):
    id: int
    submission_id: int
    questions_json: list | None
    outcome: str | None
    notes: str | None
    created_at: datetime


class IntegrityReportOut(BaseModel):
    submission_id: int
    student_id: int
    assignment_id: int | None
    analyzed_at: datetime | None
    levels_capped: bool
    signals: list[SignalOut]
    similarity_findings: list[FindingOut]
    review: ReviewOut | None
    oral_defense: list[OralOut]


class ReviewIn(BaseModel):
    status: IntegrityReviewStatus
    teacher_decision: str | None = Field(default=None, max_length=2000)
    comment: str | None = Field(default=None, max_length=2000)
    decided_by: str | None = Field(default=None, max_length=200)


class ReviewListItem(ReviewOut):
    student_id: int
    assignment_id: int | None
    max_level: Level | None


class AnalyzeOut(BaseModel):
    analyzed: int
    signals: int
    flagged: int
    failed_submission_ids: list[int]


class PairOut(BaseModel):
    finding_id: int
    submission_a_id: int
    submission_b_id: int
    student_a_id: int
    student_b_id: int
    method: str
    score: float
    shared: int | None
    cross_assignment: bool


class SimilaritySummaryOut(BaseModel):
    assignment_id: int
    pairs_total: int
    max_score: float | None
    median: float | None
    p90: float | None
    levels_capped: bool
    thresholds: dict[str, float]
    pairs: list[PairOut]


class OralOutcomeIn(BaseModel):
    outcome: str = Field(pattern="^(passed|failed|not_held)$")
    notes: str | None = Field(default=None, max_length=2000)


# ---------------------------------------------------------------- запуск анализа
@router.post("/integrity/analyze", response_model=AnalyzeOut)
def run_analysis(
    db: DbSession,
    limit: int = Query(50, ge=1, le=500),
    force: bool = False,
    submission_id: int | None = None,
):
    """Анализирует принятые сдачи, которые ещё не проверялись (force=true — повторить)."""
    settings = get_settings()
    summary = analyze_pending(db, Path(settings.storage_dir), config_from_settings(settings),
                              limit=limit, force=force, submission_id=submission_id)
    return AnalyzeOut(**summary.__dict__)


@router.put("/assignments/{assignment_id}/starter", response_model=AssignmentOut)
def upload_starter(assignment_id: int, db: DbSession, file: UploadFile = File(...)):
    """Загружает стартовый код задания (.py или .zip): он исключается из сравнения работ."""
    assignment = db.get(Assignment, assignment_id)
    if assignment is None:
        raise HTTPException(404, "Задание не найдено")
    data = file.file.read(2 * 1024 * 1024 + 1)
    try:
        store_starter(db, assignment, file.filename or "", data, Path(get_settings().storage_dir))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    db.refresh(assignment)
    return assignment


# ---------------------------------------------------------------- отчёты
@router.get("/integrity/submissions/{submission_id}", response_model=IntegrityReportOut)
def get_report(submission_id: int, db: DbSession):
    sub = db.get(Submission, submission_id)
    if sub is None:
        raise HTTPException(404, "Сдача не найдена")
    signals = db.scalars(select(IntegritySignal).where(
        IntegritySignal.submission_id == submission_id).order_by(IntegritySignal.id)).all()
    findings = db.scalars(select(SimilarityFinding).where(
        (SimilarityFinding.submission_a_id == submission_id)
        | (SimilarityFinding.submission_b_id == submission_id)
    ).order_by(SimilarityFinding.score.desc())).all()
    review = db.scalar(select(IntegrityReview).where(
        IntegrityReview.submission_id == submission_id).order_by(IntegrityReview.id.desc()))
    oral = db.scalars(select(OralDefenseCheck).where(
        OralDefenseCheck.submission_id == submission_id).order_by(OralDefenseCheck.id.desc())).all()
    return IntegrityReportOut(
        submission_id=sub.id, student_id=sub.student_id, assignment_id=sub.assignment_id,
        analyzed_at=sub.integrity_analyzed_at,
        levels_capped=not get_settings().integrity_high_levels_enabled,
        signals=signals, similarity_findings=findings, review=review, oral_defense=oral,
    )


@router.post("/integrity/submissions/{submission_id}/review", response_model=ReviewOut)
def save_review(submission_id: int, payload: ReviewIn, db: DbSession):
    """Решение преподавателя по работе. Хранится отдельно от сигналов и не меняется автоматически."""
    if db.get(Submission, submission_id) is None:
        raise HTTPException(404, "Сдача не найдена")
    if payload.status == IntegrityReviewStatus.PENDING:
        raise HTTPException(422, "Выберите решение: confirmed, dismissed или oral_defense")
    review = db.scalar(select(IntegrityReview).where(
        IntegrityReview.submission_id == submission_id).order_by(IntegrityReview.id.desc()))
    if review is None:
        review = IntegrityReview(submission_id=submission_id)
        db.add(review)
    review.status = payload.status
    review.teacher_decision = payload.teacher_decision
    review.comment = payload.comment
    review.decided_by = payload.decided_by
    review.decided_at = datetime.now(UTC)
    db.commit()
    db.refresh(review)
    return review


@router.get("/integrity/reviews", response_model=list[ReviewListItem])
def list_reviews(
    db: DbSession,
    status: IntegrityReviewStatus | None = IntegrityReviewStatus.PENDING,
    limit: int = Query(100, ge=1, le=500),
):
    query = select(IntegrityReview, Submission).join(
        Submission, IntegrityReview.submission_id == Submission.id)
    if status is not None:
        query = query.where(IntegrityReview.status == status)
    items = []
    for review, sub in db.execute(query.order_by(IntegrityReview.id).limit(limit)).all():
        levels = db.scalars(select(IntegritySignal.level).where(
            IntegritySignal.submission_id == sub.id,
            IntegritySignal.detector_version == DETECTOR_VERSION)).all()
        top = max(levels, key=lambda lv: lv.rank) if levels else None
        items.append(ReviewListItem(
            **ReviewOut.model_validate(review).model_dump(),
            student_id=sub.student_id, assignment_id=sub.assignment_id, max_level=top))
    return items


@router.get("/integrity/assignments/{assignment_id}/similarity",
            response_model=SimilaritySummaryOut)
def similarity_summary(
    assignment_id: int, db: DbSession,
    min_score: float = Query(0.0, ge=0, le=1),
    limit: int = Query(50, ge=1, le=500),
):
    """Самые похожие пары работ задания и распределение оценок сходства.

    По распределению удобно выбирать пороги: в «обычном» классе сходство низкое,
    а копии заметно выделяются.
    """
    if db.get(Assignment, assignment_id) is None:
        raise HTTPException(404, "Задание не найдено")
    findings = db.scalars(select(SimilarityFinding).where(
        SimilarityFinding.assignment_id == assignment_id,
        SimilarityFinding.detector_version == DETECTOR_VERSION,
        SimilarityFinding.score >= min_score).order_by(SimilarityFinding.score.desc())).all()
    scores = [f.score for f in findings]
    sub_ids = {i for f in findings for i in (f.submission_a_id, f.submission_b_id)}
    students = {s.id: s.student_id for s in db.scalars(
        select(Submission).where(Submission.id.in_(sub_ids or {0})))}
    s = get_settings()
    pairs = [
        PairOut(
            finding_id=f.id, submission_a_id=f.submission_a_id, submission_b_id=f.submission_b_id,
            student_a_id=students.get(f.submission_a_id, 0),
            student_b_id=students.get(f.submission_b_id, 0), method=f.method, score=f.score,
            shared=(f.matched_fragments_json or {}).get("shared"),
            cross_assignment=(f.matched_fragments_json or {}).get("other_assignment_id")
            not in (None, assignment_id),
        )
        for f in findings[:limit]
    ]
    return SimilaritySummaryOut(
        assignment_id=assignment_id, pairs_total=len(findings),
        max_score=max(scores) if scores else None,
        median=statistics.median(scores) if scores else None,
        p90=(statistics.quantiles(scores, n=10)[-1] if len(scores) >= 2 else (scores[0] if scores else None)),
        levels_capped=not s.integrity_high_levels_enabled,
        thresholds={"low": s.integrity_sim_low, "medium": s.integrity_sim_medium,
                    "high": s.integrity_sim_high},
        pairs=pairs,
    )


# ---------------------------------------------------------------- устная защита
@router.post("/integrity/submissions/{submission_id}/oral-defense", response_model=OralOut)
def make_oral_defense(submission_id: int, db: DbSession):
    """Формирует 3–5 вопросов по конкретному коду студента для устной защиты."""
    sub = db.get(Submission, submission_id)
    if sub is None:
        raise HTTPException(404, "Сдача не найдена")
    return create_oral_defense(db, sub, Path(get_settings().storage_dir))


@router.put("/integrity/oral-defense/{check_id}", response_model=OralOut)
def set_oral_outcome(check_id: int, payload: OralOutcomeIn, db: DbSession):
    check = db.get(OralDefenseCheck, check_id)
    if check is None:
        raise HTTPException(404, "Запись защиты не найдена")
    check.outcome = payload.outcome
    check.notes = payload.notes
    db.commit()
    db.refresh(check)
    return check
