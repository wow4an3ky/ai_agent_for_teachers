"""Импорт всех моделей нужен, чтобы Alembic видел их в Base.metadata."""

from app.database.models.assignments import Assignment, Rubric
from app.database.models.evaluation import EvaluationResult
from app.database.models.integrity import (
    IntegrityReview,
    IntegritySignal,
    OralDefenseCheck,
    SimilarityFinding,
    StyleProfile,
    SubmissionFingerprint,
)
from app.database.models.ops import PipelineRun, RetentionLog
from app.database.models.sandbox import SandboxRun
from app.database.models.people import Enrollment, Group, Student
from app.database.models.submissions import Attachment, Email, ProcessingEvent, Submission

__all__ = [
    "Assignment", "Attachment", "Email", "Enrollment", "EvaluationResult", "Group",
    "IntegrityReview", "IntegritySignal", "OralDefenseCheck", "ProcessingEvent",
    "PipelineRun", "RetentionLog", "Rubric", "SandboxRun", "SimilarityFinding", "Student", "StyleProfile", "Submission", "SubmissionFingerprint",
]
