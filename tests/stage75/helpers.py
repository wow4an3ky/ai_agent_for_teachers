from app.database.models import Enrollment, Student
from app.services.submission_processing import process_pending
from tests.stage5.helpers import NOW, FakeGmail, add_email, make_world  # noqa: F401


def add_student(session, group_id: int, email: str, name: str = "Пётр Петров"):
    student = Student(full_name=name, email=email)
    session.add(student)
    session.flush()
    session.add(Enrollment(student_id=student.id, group_id=group_id))
    session.commit()
    return student


def submit(session, tmp_path, gmail: FakeGmail, msg_id: str, sender: str, files: dict,
           subject: str = "LAB-01 Работа", received_at=NOW):
    gmail.add(msg_id, subject, files=files, sender=sender)
    add_email(session, msg_id, sender=sender, subject=subject, received_at=received_at)
    process_pending(session, gmail, tmp_path)
