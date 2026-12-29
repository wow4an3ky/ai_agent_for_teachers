from datetime import datetime

from sqlalchemy import ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, JsonType, created_at_column, enum_type
from app.sandbox.results import RunStatus


class SandboxRun(Base):
    """Результат запуска тестов преподавателя против работы студента."""

    __tablename__ = "sandbox_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    submission_id: Mapped[int] = mapped_column(ForeignKey("submissions.id", ondelete="CASCADE"))
    status: Mapped[RunStatus] = mapped_column(enum_type(RunStatus))
    passed: Mapped[int] = mapped_column(Integer, default=0)
    failed: Mapped[int] = mapped_column(Integer, default=0)
    errors: Mapped[int] = mapped_column(Integer, default=0)
    skipped: Mapped[int] = mapped_column(Integer, default=0)
    total: Mapped[int] = mapped_column(Integer, default=0)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    exit_code: Mapped[int | None] = mapped_column(Integer)
    report_json: Mapped[dict | None] = mapped_column(JsonType)  # тесты, ошибки сбора, заметки
    output_tail: Mapped[str | None] = mapped_column(Text)
    tests_sha256: Mapped[str | None] = mapped_column(String(64))  # какая версия тестов
    image: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = created_at_column()
