from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy import UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, JsonType, created_at_column, enum_type
from app.database.models.enums import EmailAuthStatus, EmailProcessingStatus, SubmissionStatus


class Email(Base):
    __tablename__ = "emails"
    __table_args__ = (UniqueConstraint("provider", "external_message_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    provider: Mapped[str] = mapped_column(String(50), default="gmail")
    external_message_id: Mapped[str] = mapped_column(String(255))
    rfc_message_id: Mapped[str | None] = mapped_column(String(500))  # заголовок Message-ID
    sender: Mapped[str] = mapped_column(String(320))
    reply_to: Mapped[str | None] = mapped_column(String(320))
    subject: Mapped[str | None] = mapped_column(Text)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # Gmail internalDate
    auth_status: Mapped[EmailAuthStatus] = mapped_column(
        enum_type(EmailAuthStatus), default=EmailAuthStatus.UNKNOWN
    )
    auth_results_json: Mapped[dict | None] = mapped_column(JsonType)
    processing_status: Mapped[EmailProcessingStatus] = mapped_column(
        enum_type(EmailProcessingStatus), default=EmailProcessingStatus.PENDING
    )
    created_at: Mapped[datetime] = created_at_column()


class Submission(Base):
    __tablename__ = "submissions"
    # Примечание: если assignment_id IS NULL, SQL не проверяет уникальность
    # (NULL != NULL); такие отправки ждут ручного уточнения задания.
    __table_args__ = (UniqueConstraint("student_id", "assignment_id", "attempt_no"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id"))
    assignment_id: Mapped[int | None] = mapped_column(ForeignKey("assignments.id"))
    email_id: Mapped[int | None] = mapped_column(ForeignKey("emails.id"))
    attempt_no: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[SubmissionStatus] = mapped_column(
        enum_type(SubmissionStatus), default=SubmissionStatus.REGISTERED
    )
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    is_late: Mapped[bool] = mapped_column(Boolean, default=False)
    late_minutes: Mapped[int] = mapped_column(Integer, default=0)
    is_counted: Mapped[bool] = mapped_column(Boolean, default=False)
    integrity_analyzed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created_at_column()

    attachments: Mapped[list["Attachment"]] = relationship(
        back_populates="submission", cascade="all, delete-orphan"
    )


class Attachment(Base):
    __tablename__ = "attachments"

    id: Mapped[int] = mapped_column(primary_key=True)
    submission_id: Mapped[int] = mapped_column(ForeignKey("submissions.id", ondelete="CASCADE"))
    filename: Mapped[str] = mapped_column(String(500))
    mime_type: Mapped[str | None] = mapped_column(String(200))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    storage_path: Mapped[str] = mapped_column(String(500))  # внутреннее имя, не имя студента
    file_metadata_json: Mapped[dict | None] = mapped_column(JsonType)
    extracted_text_path: Mapped[str | None] = mapped_column(String(500))

    submission: Mapped[Submission] = relationship(back_populates="attachments")


class ProcessingEvent(Base):
    __tablename__ = "processing_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    submission_id: Mapped[int | None] = mapped_column(ForeignKey("submissions.id"))
    stage: Mapped[str] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(50))
    details_json: Mapped[dict | None] = mapped_column(JsonType)
    created_at: Mapped[datetime] = created_at_column()
