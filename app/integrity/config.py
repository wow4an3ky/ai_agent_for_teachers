from dataclasses import dataclass


@dataclass
class IntegrityConfig:
    high_levels_enabled: bool = False  # включать medium/high только после калибровки порогов
    sim_low: float = 0.45
    sim_medium: float = 0.60
    sim_high: float = 0.80
    min_fingerprints: int = 15  # меньше — файл слишком мал для сравнения
    text_min_words: int = 80
    kgram: int = 6
    window: int = 5
    max_findings_per_submission: int = 5
