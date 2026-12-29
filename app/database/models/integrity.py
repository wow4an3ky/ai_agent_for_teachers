from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, JsonType, created_at_column, enum_type
from app.database.models.enums import IntegrityLevel, IntegrityReviewStatus


class SimilarityFinding(Base):
    __tablename__ = "similarity_findings"

    id: Mapped[int] = mapped_column(primary_key=True)
    assignment_id: Mapped[int] = mapped_column(ForeignKey("assignments.id"))
    submission_a_id: Mapped[int] = mapped_column(ForeignKey("submissions.id"))
    submission_b_id: Mapped[int] = mapped_column(ForeignKey("submissions.id"))
    method: Mapped[str] = mapped_column(String(100))
    score: Mapped[float] = mapped_column(Float)
    matched_fragments_json: Mapped[dict | list | None] = mapped_column(JsonType)
    detector_version: Mapped[str] = mapped_column(String(50))
    created_at: Mapped[datetime] = created_at_column()


class IntegritySignal(Base):
    """Сигнал добросовестности. Это подсказка, а не вердикт."""

    __tablename__ = "integrity_signals"

    id: Mapped[int] = mapped_column(primary_key=True)
    submission_id: Mapped[int] = mapped_column(ForeignKey("submissions.id"))
    signal_type: Mapped[str] = mapped_column(String(100))
    level: Mapped[IntegrityLevel] = mapped_column(enum_type(IntegrityLevel))
    score: Mapped[float | None] = mapped_column(Float)
    evidence_json: Mapped[dict | list | None] = mapped_column(JsonType)
    explanation: Mapped[str | None] = mapped_column(Text)
    limitations: Mapped[str | None] = mapped_column(Text)
    detector_version: Mapped[str] = mapped_column(String(50))
    created_at: Mapped[datetime] = created_at_column()


class IntegrityReview(Base):
    """Решение преподавателя; хранится отдельно от сигналов."""

    __tablename__ = "integrity_reviews"

    id: Mapped[int] = mapped_column(primary_key=True)
    submission_id: Mapped[int] = mapped_column(ForeignKey("submissions.id"))
    status: Mapped[IntegrityReviewStatus] = mapped_column(
        enum_type(IntegrityReviewStatus), default=IntegrityReviewStatus.PENDING
    )
    teacher_decision: Mapped[str | None] = mapped_column(Text)
    comment: Mapped[str | None] = mapped_column(Text)
    decided_by: Mapped[str | None] = mapped_column(String(200))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class OralDefenseCheck(Base):
    __tablename__ = "oral_defense_checks"

    id: Mapped[int] = mapped_column(primary_key=True)
    submission_id: Mapped[int] = mapped_column(ForeignKey("submissions.id"))
    questions_json: Mapped[list | None] = mapped_column(JsonType)
    outcome: Mapped[str | None] = mapped_column(String(50))
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created_at_column()


class StyleProfile(Base):
    __tablename__ = "style_profiles"

    id: Mapped[int] = mapped_column(primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id"), unique=True)
    features_json: Mapped[dict | None] = mapped_column(JsonType)
    based_on_n: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class SubmissionFingerprint(Base):
    """Отпечатки работы для поиска сходства и признаки стиля (kind: code | text)."""

    __tablename__ = "submission_fingerprints"
    __table_args__ = (UniqueConstraint("submission_id", "kind"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    submission_id: Mapped[int] = mapped_column(ForeignKey("submissions.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(20))
    items_json: Mapped[list | None] = mapped_column(JsonType)  # [[отпечаток, "файл:строка"], ...]
    token_count: Mapped[int] = mapped_column(Integer, default=0)
    features_json: Mapped[dict | None] = mapped_column(JsonType)  # признаки стиля (kind=code)
    normalizer_version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = created_at_column()
