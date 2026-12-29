from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, JsonType, created_at_column, enum_type
from app.database.models.enums import CountedAttemptPolicy, LatePolicy


class Assignment(Base):
    __tablename__ = "assignments"
    __table_args__ = (UniqueConstraint("group_id", "code"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    # Код задания, который студент пишет в теме письма (например, LAB-01); уникален в группе
    code: Mapped[str | None] = mapped_column(String(50))
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    group_id: Mapped[int] = mapped_column(ForeignKey("groups.id"))

    # Дедлайн в UTC + часовой пояс курса для отображения
    deadline_utc: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deadline_tz: Mapped[str] = mapped_column(String(64), default="UTC")
    grace_minutes: Mapped[int] = mapped_column(Integer, default=0)
    # Оценивание: максимальный балл и штраф за каждые сутки опоздания (late_policy=penalty)
    max_score: Mapped[float] = mapped_column(Float, default=100.0, server_default="100")
    late_penalty_percent_per_day: Mapped[float] = mapped_column(
        Float, default=10.0, server_default="10"
    )
    late_policy: Mapped[LatePolicy] = mapped_column(
        enum_type(LatePolicy), default=LatePolicy.ACCEPT_FLAG
    )
    counted_attempt_policy: Mapped[CountedAttemptPolicy] = mapped_column(
        enum_type(CountedAttemptPolicy), default=CountedAttemptPolicy.LAST_ON_TIME
    )

    # Для проверки добросовестности
    starter_code_path: Mapped[str | None] = mapped_column(String(500))
    allowed_imports_json: Mapped[list | None] = mapped_column(JsonType)

    # Файл с pytest-тестами преподавателя
    tests_path: Mapped[str | None] = mapped_column(String(500))
    tests_sha256: Mapped[str | None] = mapped_column(String(64))

    created_at: Mapped[datetime] = created_at_column()


class Rubric(Base):
    __tablename__ = "rubrics"
    __table_args__ = (UniqueConstraint("assignment_id", "version"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    assignment_id: Mapped[int] = mapped_column(ForeignKey("assignments.id", ondelete="CASCADE"))
    criteria_json: Mapped[dict] = mapped_column(JsonType)
    max_score: Mapped[float]
    version: Mapped[int] = mapped_column(Integer, default=1)
