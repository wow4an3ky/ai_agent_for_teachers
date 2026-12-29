import re
from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.sandbox.results import RunStatus
from app.database.models.enums import CountedAttemptPolicy, LatePolicy, SubmissionStatus
from app.services.assignment_codes import normalize_code

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------- группы
class GroupCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    course: str | None = Field(default=None, max_length=200)

    @field_validator("name")
    @classmethod
    def _strip_name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Название не может быть пустым")
        return v


class GroupOut(ORMModel):
    id: int
    name: str
    course: str | None
    created_at: datetime


# ---------- студенты
def _check_email(v: str) -> str:
    v = v.strip()
    if len(v) > 320 or not EMAIL_RE.match(v):
        raise ValueError("Некорректный email")
    return v


class StudentCreate(BaseModel):
    full_name: str = Field(min_length=1, max_length=200)
    email: str
    group_ids: list[int] = Field(default_factory=list)

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        return _check_email(v)

    @field_validator("full_name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("ФИО не может быть пустым")
        return v


class StudentOut(BaseModel):
    id: int
    full_name: str
    email: str
    created_at: datetime
    group_ids: list[int]


class EnrollmentCreate(BaseModel):
    group_id: int


class EnrollmentOut(ORMModel):
    id: int
    student_id: int
    group_id: int


# ---------- задания
def _utc(v: datetime | None) -> datetime | None:
    if v is not None and v.tzinfo is None:
        return v.replace(tzinfo=UTC)  # дата без пояса считается UTC
    return v


def _code(v: str | None) -> str | None:
    if v is None or not v.strip():
        return None
    return normalize_code(v)


class AssignmentCreate(BaseModel):
    code: str | None = Field(default=None, max_length=50)  # например, LAB-01
    title: str = Field(min_length=1, max_length=200)
    description: str | None = None
    group_id: int
    deadline_utc: datetime | None = None
    deadline_tz: str = Field(default="UTC", max_length=64)
    grace_minutes: int = Field(default=0, ge=0, le=10080)
    max_score: float = Field(default=100.0, gt=0, le=1000)
    late_penalty_percent_per_day: float = Field(default=10.0, ge=0, le=100)
    late_policy: LatePolicy = LatePolicy.ACCEPT_FLAG
    counted_attempt_policy: CountedAttemptPolicy = CountedAttemptPolicy.LAST_ON_TIME
    allowed_imports_json: list[str] | None = None

    @field_validator("code")
    @classmethod
    def _norm_code(cls, v: str | None) -> str | None:
        return _code(v)

    @field_validator("deadline_utc")
    @classmethod
    def _deadline(cls, v: datetime | None) -> datetime | None:
        return _utc(v)


class AssignmentUpdate(BaseModel):
    """Все поля необязательные; группу менять нельзя."""

    code: str | None = Field(default=None, max_length=50)
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    deadline_utc: datetime | None = None
    deadline_tz: str | None = Field(default=None, max_length=64)
    grace_minutes: int | None = Field(default=None, ge=0, le=10080)
    max_score: float | None = Field(default=None, gt=0, le=1000)
    late_penalty_percent_per_day: float | None = Field(default=None, ge=0, le=100)
    late_policy: LatePolicy | None = None
    counted_attempt_policy: CountedAttemptPolicy | None = None
    allowed_imports_json: list[str] | None = None

    @field_validator("code")
    @classmethod
    def _norm_code(cls, v: str | None) -> str | None:
        return _code(v)

    @field_validator("deadline_utc")
    @classmethod
    def _deadline(cls, v: datetime | None) -> datetime | None:
        return _utc(v)


class AssignmentOut(ORMModel):
    id: int
    code: str | None
    title: str
    description: str | None
    group_id: int
    deadline_utc: datetime | None
    deadline_tz: str
    grace_minutes: int
    max_score: float = 100.0
    late_penalty_percent_per_day: float = 10.0
    late_policy: LatePolicy
    counted_attempt_policy: CountedAttemptPolicy
    allowed_imports_json: list[str] | None
    tests_sha256: str | None = None
    starter_code_path: str | None = None
    created_at: datetime


# ---------- сдачи
class AttachmentOut(ORMModel):
    id: int
    filename: str
    mime_type: str | None
    size_bytes: int
    sha256: str
    file_metadata_json: dict | None = None


class SubmissionOut(ORMModel):
    id: int
    student_id: int
    assignment_id: int | None
    email_id: int | None
    attempt_no: int
    status: SubmissionStatus
    submitted_at: datetime
    is_late: bool
    late_minutes: int
    is_counted: bool
    attachments: list[AttachmentOut]


# ---------- запуски тестов
class SandboxRunOut(ORMModel):
    id: int
    submission_id: int
    status: RunStatus
    passed: int
    failed: int
    errors: int
    skipped: int
    total: int
    duration_ms: int
    exit_code: int | None
    report_json: dict | None
    output_tail: str | None
    tests_sha256: str | None
    image: str | None
    created_at: datetime
