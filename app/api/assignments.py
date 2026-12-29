from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.deps import DbSession
from app.api.schemas import AssignmentCreate, AssignmentOut, AssignmentUpdate
from app.database.models import Assignment, Group

router = APIRouter(prefix="/assignments", tags=["assignments"])

DUP_CODE = "В этой группе уже есть задание с таким кодом"


def _code_taken(db, group_id: int, code: str | None, exclude_id: int | None = None) -> bool:
    if code is None:
        return False
    query = select(Assignment.id).where(Assignment.group_id == group_id, Assignment.code == code)
    if exclude_id is not None:
        query = query.where(Assignment.id != exclude_id)
    return db.scalar(query) is not None


@router.post("", response_model=AssignmentOut, status_code=201)
def create_assignment(payload: AssignmentCreate, db: DbSession):
    if db.get(Group, payload.group_id) is None:
        raise HTTPException(404, "Группа не найдена")
    if _code_taken(db, payload.group_id, payload.code):
        raise HTTPException(409, DUP_CODE)
    assignment = Assignment(**payload.model_dump())
    db.add(assignment)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, DUP_CODE) from None
    db.refresh(assignment)
    return assignment


@router.get("", response_model=list[AssignmentOut])
def list_assignments(
    db: DbSession,
    group_id: int | None = None,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    query = select(Assignment)
    if group_id is not None:
        query = query.where(Assignment.group_id == group_id)
    return db.scalars(query.order_by(Assignment.id).limit(limit).offset(offset)).all()


@router.get("/{assignment_id}", response_model=AssignmentOut)
def get_assignment(assignment_id: int, db: DbSession):
    assignment = db.get(Assignment, assignment_id)
    if assignment is None:
        raise HTTPException(404, "Задание не найдено")
    return assignment


@router.patch("/{assignment_id}", response_model=AssignmentOut)
def update_assignment(assignment_id: int, payload: AssignmentUpdate, db: DbSession):
    assignment = db.get(Assignment, assignment_id)
    if assignment is None:
        raise HTTPException(404, "Задание не найдено")
    changes = payload.model_dump(exclude_unset=True)
    if "code" in changes and _code_taken(db, assignment.group_id, changes["code"], assignment.id):
        raise HTTPException(409, DUP_CODE)
    for field, value in changes.items():
        setattr(assignment, field, value)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, DUP_CODE) from None
    db.refresh(assignment)
    return assignment
