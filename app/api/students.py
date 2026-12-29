from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.deps import DbSession
from app.api.schemas import EnrollmentCreate, EnrollmentOut, StudentCreate, StudentOut
from app.database.models import Enrollment, Group, Student
from app.database.models.people import normalize_email

router = APIRouter(prefix="/students", tags=["students"])

DUP_EMAIL = "Студент с таким email уже существует"


def to_out(student: Student) -> StudentOut:
    return StudentOut(
        id=student.id,
        full_name=student.full_name,
        email=student.email,
        created_at=student.created_at,
        group_ids=sorted(e.group_id for e in student.enrollments),
    )


@router.post("", response_model=StudentOut, status_code=201)
def create_student(payload: StudentCreate, db: DbSession):
    if db.scalar(select(Student).where(Student.email_normalized == normalize_email(payload.email))):
        raise HTTPException(409, DUP_EMAIL)

    group_ids = set(payload.group_ids)
    if group_ids:
        found = set(db.scalars(select(Group.id).where(Group.id.in_(group_ids))))
        missing = group_ids - found
        if missing:
            raise HTTPException(404, f"Группы не найдены: {sorted(missing)}")

    student = Student(full_name=payload.full_name, email=payload.email)
    db.add(student)
    try:
        db.flush()
        for gid in group_ids:
            db.add(Enrollment(student_id=student.id, group_id=gid))
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, DUP_EMAIL) from None
    db.refresh(student)
    return to_out(student)


@router.get("", response_model=list[StudentOut])
def list_students(
    db: DbSession,
    group_id: int | None = None,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    query = select(Student)
    if group_id is not None:
        query = query.join(Enrollment).where(Enrollment.group_id == group_id)
    students = db.scalars(query.order_by(Student.full_name).limit(limit).offset(offset)).all()
    return [to_out(s) for s in students]


@router.get("/{student_id}", response_model=StudentOut)
def get_student(student_id: int, db: DbSession):
    student = db.get(Student, student_id)
    if student is None:
        raise HTTPException(404, "Студент не найден")
    return to_out(student)


@router.post("/{student_id}/enrollments", response_model=EnrollmentOut, status_code=201)
def add_enrollment(student_id: int, payload: EnrollmentCreate, db: DbSession):
    if db.get(Student, student_id) is None:
        raise HTTPException(404, "Студент не найден")
    if db.get(Group, payload.group_id) is None:
        raise HTTPException(404, "Группа не найдена")
    exists = db.scalar(
        select(Enrollment).where(
            Enrollment.student_id == student_id, Enrollment.group_id == payload.group_id
        )
    )
    if exists:
        raise HTTPException(409, "Студент уже состоит в этой группе")
    enrollment = Enrollment(student_id=student_id, group_id=payload.group_id)
    db.add(enrollment)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Студент уже состоит в этой группе") from None
    db.refresh(enrollment)
    return enrollment
