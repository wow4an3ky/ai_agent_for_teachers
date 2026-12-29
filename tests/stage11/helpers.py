"""Запуск тестов преподавателя прямо в процессе, без Docker, для демонстрационных решений.

Используется только для собственных демо-решений проекта (им можно доверять). Чужой код
студентов так запускать нельзя: для него есть песочница.
"""

import importlib.util
import sys
from pathlib import Path

from app.sandbox.results import RunOutcome, outcome_from_result


def exec_tests(workspace_dir: Path, tests_file: Path) -> RunOutcome:
    sys.path.insert(0, str(workspace_dir))
    sys.modules.pop("lab1", None)
    try:
        spec = importlib.util.spec_from_file_location("demo_teacher_tests", tests_file)
        module = importlib.util.module_from_spec(spec)
        try:
            spec.loader.exec_module(module)
        except Exception as exc:
            return outcome_from_result(
                {"tests": [], "collection_errors": [
                    {"nodeid": tests_file.name, "message": f"{type(exc).__name__}: {exc}"}]},
                1, 5, "")
        tests = []
        for name in sorted(dir(module)):
            if not name.startswith("test_"):
                continue
            try:
                getattr(module, name)()
                tests.append({"nodeid": name, "outcome": "passed", "duration": 0.0, "message": None})
            except Exception as exc:
                tests.append({"nodeid": name, "outcome": "failed", "duration": 0.0,
                              "message": f"{type(exc).__name__}: {exc}"})
        return outcome_from_result({"tests": tests, "collection_errors": []}, 0, 5, "")
    finally:
        sys.path.remove(str(workspace_dir))
        sys.modules.pop("lab1", None)


class InProcessRunner:
    """Подмена песочницы для тестов демо: настоящие результаты тестов без Docker."""

    def health(self):
        return {"docker_available": True, "image_present": True, "detail": None}

    def run_pytest(self, workspace_dir, tests_dir, limits):
        return exec_tests(workspace_dir, tests_dir / "test_assignment.py")
