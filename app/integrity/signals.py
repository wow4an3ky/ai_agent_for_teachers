from dataclasses import dataclass, field

from app.integrity.levels import Level


@dataclass
class Signal:
    signal_type: str
    level: Level
    explanation: str
    limitations: str
    score: float | None = None
    evidence: dict = field(default_factory=dict)
