from app.integrity.levels import Level


def should_flag(signals: list[tuple[str, Level]]) -> bool:
    """Правило флага для преподавателя: высокое сходство с другой работой
    либо не менее двух разных сигналов уровня medium и выше."""
    if any(t.startswith("peer_similarity") and level == Level.HIGH for t, level in signals):
        return True
    strong_types = {t for t, level in signals if level.rank >= Level.MEDIUM.rank}
    return len(strong_types) >= 2
