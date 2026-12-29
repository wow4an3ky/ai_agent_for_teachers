from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.deps import DbSession
from app.api.schemas import GroupCreate, GroupOut
from app.database.models import Group

router = APIRouter(prefix="/groups", tags=["groups"])


@router.post("", response_model=GroupOut, status_code=201)
def create_group(payload: GroupCreate, db: DbSession):
    if db.scalar(select(Group).where(Group.name == payload.name)):
        raise HTTPException(409, "Группа с таким названием уже существует")
    group = Group(name=payload.name, course=payload.course)
    db.add(group)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Группа с таким названием уже существует") from None
    db.refresh(group)
    return group


@router.get("", response_model=list[GroupOut])
def list_groups(db: DbSession, limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0)):
    return db.scalars(select(Group).order_by(Group.name).limit(limit).offset(offset)).all()


@router.get("/{group_id}", response_model=GroupOut)
def get_group(group_id: int, db: DbSession):
    group = db.get(Group, group_id)
    if group is None:
        raise HTTPException(404, "Группа не найдена")
    return group
