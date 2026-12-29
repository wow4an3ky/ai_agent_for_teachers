from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship, validates

from app.database.base import Base, created_at_column


def normalize_email(value: str) -> str:
    return value.strip().lower()


class Group(Base):
    __tablename__ = "groups"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    course: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = created_at_column()

    enrollments: Mapped[list["Enrollment"]] = relationship(back_populates="group")


class Student(Base):
    __tablename__ = "students"

    id: Mapped[int] = mapped_column(primary_key=True)
    full_name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str] = mapped_column(String(320))
    # Уникален в пределах системы; заполняется автоматически из email
    email_normalized: Mapped[str] = mapped_column(String(320), unique=True)
    created_at: Mapped[datetime] = created_at_column()

    enrollments: Mapped[list["Enrollment"]] = relationship(back_populates="student")

    @validates("email")
    def _sync_normalized(self, _key: str, value: str) -> str:
        self.email_normalized = normalize_email(value)
        return value.strip()


class Enrollment(Base):
    """Членство студента в группе (студент может быть в нескольких группах)."""

    __tablename__ = "enrollments"
    __table_args__ = (UniqueConstraint("student_id", "group_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id", ondelete="CASCADE"))
    group_id: Mapped[int] = mapped_column(ForeignKey("groups.id", ondelete="CASCADE"))
    active_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    active_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    student: Mapped[Student] = relationship(back_populates="enrollments")
    group: Mapped[Group] = relationship(back_populates="enrollments")
