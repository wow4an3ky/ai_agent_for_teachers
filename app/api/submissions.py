from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.api.deps import DbSession
from app.api.schemas import SubmissionOut
from app.database.models import Submission
from app.database.models.enums import SubmissionStatus

router = APIRouter(prefix="/submissions", tags=["submissions"])


@router.get("", response_model=list[SubmissionOut])
def list_submissions(
    db: DbSession,
    student_id: int | None = None,
    assignment_id: int | None = None,
    status: SubmissionStatus | None = None,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    query = select(Submission).options(selectinload(Submission.attachments))
    if student_id is not None:
        query = query.where(Submission.student_id == student_id)
    if assignment_id is not None:
        query = query.where(Submission.assignment_id == assignment_id)
    if status is not None:
        query = query.where(Submission.status == status)
    return db.scalars(query.order_by(Submission.id.desc()).limit(limit).offset(offset)).all()


@router.get("/{submission_id}", response_model=SubmissionOut)
def get_submission(submission_id: int, db: DbSession):
    sub = db.get(Submission, submission_id)
    if sub is None:
        raise HTTPException(404, "Сдача не найдена")
    return sub
