"""Создаёт демонстрационные данные и прогоняет их через весь конвейер.

Запуск из корня проекта:
    python scripts/seed_demo.py            # создать
    python scripts/seed_demo.py --reset    # удалить старые демо-данные и создать заново
    python scripts/seed_demo.py --no-tests # без Docker: пропустить запуск тестов

Затронуты только данные группы ДЕМО-1 и письма demo-*; ваши данные не удаляются.
"""

import argparse
from pathlib import Path

from app.core.config import get_settings
from app.database.session import get_session_factory
from app.demo.seed import DemoExists, reset_demo, seed_demo
from app.integrity.config import IntegrityConfig
from app.sandbox.docker_runner import DockerConfig, DockerRunner


def main() -> None:
    parser = argparse.ArgumentParser(description="Демо-данные Academic AI Agent")
    parser.add_argument("--reset", action="store_true", help="удалить прежние демо-данные")
    parser.add_argument("--no-tests", action="store_true", help="не запускать тесты в Docker")
    args = parser.parse_args()

    settings = get_settings()
    storage = Path(settings.storage_dir)
    runner = None
    if not args.no_tests:
        runner = DockerRunner(DockerConfig(image=settings.sandbox_image,
                                           docker_bin=settings.docker_bin,
                                           runtime=settings.sandbox_runtime))
        health = runner.health()
        if not (health["docker_available"] and health["image_present"]):
            print("Docker или образ песочницы недоступны:", health["detail"])
            print("Запустите Docker Desktop и соберите образ, либо добавьте --no-tests.")
            raise SystemExit(1)

    with get_session_factory()() as db:
        if args.reset:
            print(f"Удалено демо-сдач: {reset_demo(db, storage)}")
        try:
            result = seed_demo(db, storage, runner=runner, settings=settings,
                               integrity_cfg=IntegrityConfig(high_levels_enabled=True))
        except DemoExists as exc:
            print(exc)
            raise SystemExit(1) from exc

    print(f"\nГотово. Конвейер: {result.pipeline.status}")
    for s in result.pipeline.steps:
        state = "пропущен" if s.skipped else ("ок" if s.ok else f"ОШИБКА {s.error}")
        print(f"  {s.name:15s} {state:10s} {s.counts}")
    print("\nСмотрите в браузере (сервер: uvicorn app.main:app --reload):")
    print(f"  http://localhost:8000/reports/assignments/{result.assignment_id}   ведомость")
    print("  http://localhost:8000/reports/review                              флаги добросовестности")
    print("  http://localhost:8000/docs                                        API")


if __name__ == "__main__":
    main()
