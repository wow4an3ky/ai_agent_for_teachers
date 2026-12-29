from datetime import datetime

from sqlalchemy import DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, JsonType, created_at_column


class RetentionLog(Base):
    __tablename__ = "retention_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    entity_type: Mapped[str] = mapped_column(String(100))
    entity_id: Mapped[int] = mapped_column(Integer)
    action: Mapped[str] = mapped_column(String(50))  # deleted / anonymized
    executed_at: Mapped[datetime] = created_at_column()


class PipelineRun(Base):
    """Один проход конвейера: приём писем -> обработка -> тесты -> добросовестность -> оценки."""

    __tablename__ = "pipeline_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    trigger: Mapped[str] = mapped_column(String(20), default="api")  # api | worker
    status: Mapped[str] = mapped_column(String(20), default="running")  # running|ok|partial|failed
    started_at: Mapped[datetime] = created_at_column()
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    steps_json: Mapped[list | None] = mapped_column(JsonType)
    error: Mapped[str | None] = mapped_column(Text)
