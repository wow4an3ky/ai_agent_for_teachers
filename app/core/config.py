from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://academic:academic@localhost:5432/academic"
    storage_dir: str = "./storage"
    log_level: str = "INFO"

    # Gmail
    gmail_credentials_file: str = "./secrets/credentials.json"
    gmail_token_file: str = "./secrets/token.json"
    # По умолчанию только свежие письма во входящих, чтобы первая синхронизация не тянула весь ящик
    gmail_query: str = "in:inbox newer_than:14d"
    gmail_max_messages: int = 50

    # Вложения
    max_attachment_mb: int = 10
    max_attachments_per_email: int = 10

    # Песочница для запуска кода студентов
    docker_bin: str = "docker"
    sandbox_image: str = "academic-sandbox:latest"
    sandbox_runtime: str = ""  # например, runsc (gVisor)
    sandbox_timeout_seconds: int = 30
    sandbox_memory_mb: int = 256
    sandbox_cpus: float = 1.0
    sandbox_pids_limit: int = 64

    # Защита доступа (HTTP Basic). Пустой пароль = защита выключена (только для локальной работы!)
    admin_user: str = "admin"
    admin_password: str = ""

    # Проверка добросовестности. Пока пороги не откалиброваны на ваших данных,
    # уровни medium/high не выдаются (см. раздел «Калибровка» в инструкции).
    integrity_high_levels_enabled: bool = False
    integrity_sim_low: float = 0.45
    integrity_sim_medium: float = 0.60
    integrity_sim_high: float = 0.80
    integrity_min_fingerprints: int = 15


@lru_cache
def get_settings() -> Settings:
    return Settings()
