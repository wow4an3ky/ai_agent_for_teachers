from datetime import datetime

from sqlalchemy import Float, ForeignKey, Integer
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, JsonType, created_at_column, enum_type
from app.database.models.enums import ReviewStatus


class EvaluationResult(Base):
    """История результатов проверки; прошлые записи не перезаписываются."""

    __tablename__ = "evaluation_results"

    id: Mapped[int] = mapped_column(primary_key=True)
    submission_id: Mapped[int] = mapped_column(ForeignKey("submissions.id"))
    rubric_version: Mapped[int | None] = mapped_column(Integer)
    score: Mapped[float | None] = mapped_column(Float)
    result_json: Mapped[dict | None] = mapped_column(JsonType)
    review_status: Mapped[ReviewStatus] = mapped_column(
        enum_type(ReviewStatus), default=ReviewStatus.NEEDS_TEACHER_REVIEW
    )
    created_at: Mapped[datetime] = created_at_column()
