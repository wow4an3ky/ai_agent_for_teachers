import enum


class Level(str, enum.Enum):
    INFO = "info"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"

    @property
    def rank(self) -> int:
        return ("info", "low", "medium", "high").index(self.value)


def cap_level(level: Level, high_levels_enabled: bool) -> Level:
    """До калибровки порогов уровни medium/high не выдаются."""
    if not high_levels_enabled and level.rank > Level.LOW.rank:
        return Level.LOW
    return level
