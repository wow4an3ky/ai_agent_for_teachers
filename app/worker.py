"""Фоновый воркер: периодически запускает конвейер обработки.

Запуск:  python -m app.worker --interval 300      (один проход:  --once)
Остановка: Ctrl+C. При подряд идущих сбоях пауза между проходами растёт (до часа).
"""

import argparse
import logging
import time
from pathlib import Path

from app.core.config import get_settings
from app.core.logging import setup_logging
from app.core.retry import next_delay
from app.database.session import get_session_factory
from app.integrity.config import IntegrityConfig
from app.sandbox.docker_runner import DockerConfig, DockerRunner
from app.services.integrity_service import config_from_settings
from app.services.pipeline import run_pipeline

log = logging.getLogger("worker")


def build_gmail_client():
    """None, если Gmail не настроен: остальные шаги конвейера всё равно выполняются."""
    try:
        from app.integrations.gmail.auth import build_service
        from app.integrations.gmail.client import GmailClient

        return GmailClient(build_service())
    except Exception as exc:  # нет токена, нет библиотек, нет сети
        log.warning("Gmail недоступен: %s", exc)
        return None


def run_once(use_gmail: bool = True) -> bool:
    settings = get_settings()
    runner = DockerRunner(DockerConfig(image=settings.sandbox_image, docker_bin=settings.docker_bin,
                                       runtime=settings.sandbox_runtime))
    integrity_cfg: IntegrityConfig = config_from_settings(settings)
    with get_session_factory()() as db:
        result = run_pipeline(
            db, storage_dir=Path(settings.storage_dir),
            gmail_client=build_gmail_client() if use_gmail else None, runner=runner,
            settings=settings, integrity_cfg=integrity_cfg, trigger="worker")
    for s in result.steps:
        mark = "пропущен" if s.skipped else ("ок" if s.ok else "ОШИБКА")
        log.info("  %-15s %-9s %s", s.name, mark, s.error or s.counts)
    log.info("Конвейер: %s", result.status if not result.skipped_reason else result.skipped_reason)
    return result.status in ("ok", "skipped")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Воркер обработки работ")
    parser.add_argument("--interval", type=float, default=300, help="пауза между проходами, сек")
    parser.add_argument("--once", action="store_true", help="выполнить один проход и выйти")
    parser.add_argument("--no-gmail", action="store_true", help="не обращаться к Gmail")
    args = parser.parse_args(argv)
    setup_logging(get_settings().log_level)

    failures = 0
    try:
        while True:
            try:
                ok = run_once(use_gmail=not args.no_gmail)
            except Exception:
                log.exception("Проход завершился сбоем")
                ok = False
            if args.once:
                break
            failures = 0 if ok else failures + 1
            delay = next_delay(args.interval, failures)
            log.info("Следующий проход через %.0f с", delay)
            time.sleep(delay)
    except KeyboardInterrupt:
        log.info("Воркер остановлен")


if __name__ == "__main__":
    main()
