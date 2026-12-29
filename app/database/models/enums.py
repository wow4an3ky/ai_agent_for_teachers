import enum

from app.integrity.levels import Level as IntegrityLevel  # noqa: F401


class LatePolicy(str, enum.Enum):
    ACCEPT_FLAG = "accept_flag"
    PENALTY = "penalty"
    REJECT = "reject"


class CountedAttemptPolicy(str, enum.Enum):
    LAST_ON_TIME = "last_on_time"
    LAST = "last"
    BEST = "best"
    FIRST = "first"


class EmailAuthStatus(str, enum.Enum):
    UNKNOWN = "unknown"
    VERIFIED = "verified"
    FAILED = "failed"


class EmailProcessingStatus(str, enum.Enum):
    PENDING = "pending"
    PROCESSED = "processed"
    FAILED = "failed"
    UNKNOWN_SENDER = "unknown_sender"


class SubmissionStatus(str, enum.Enum):
    REGISTERED = "registered"
    INCOMPLETE = "incomplete"  # нет вложений
    NEEDS_IDENTITY_CHECK = "needs_identity_check"
    NEEDS_ASSIGNMENT = "needs_assignment"  # не удалось определить задание
    PROCESSING = "processing"
    PROCESSED = "processed"
    FAILED = "failed"


class ReviewStatus(str, enum.Enum):
    NEEDS_TEACHER_REVIEW = "needs_teacher_review"
    APPROVED = "approved"
    REJECTED = "rejected"


class IntegrityReviewStatus(str, enum.Enum):
    PENDING = "pending"
    CONFIRMED = "confirmed"
    DISMISSED = "dismissed"
    ORAL_DEFENSE = "oral_defense"
