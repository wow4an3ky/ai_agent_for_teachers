"""Результат запуска тестов в песочнице. Чистый модуль: без БД и Docker."""

import enum
import json
import re
from dataclasses import dataclass, field


class RunStatus(str, enum.Enum):
    PASSED = "passed"
    FAILED = "failed"
    NO_TESTS = "no_tests"
    COLLECTION_ERROR = "collection_error"  # синтаксическая ошибка / нет нужного модуля
    TIMEOUT = "timeout"
    OUTPUT_LIMIT = "output_limit"
    OOM_OR_KILLED = "oom_or_killed"
    RUNNER_ERROR = "runner_error"  # проблема с Docker/образом, а не с работой студента
    NO_SOLUTION = "no_solution"  # в сдаче нет Python-файлов


@dataclass
class Limits:
    timeout_s: int = 30
    memory_mb: int = 256
    cpus: float = 1.0
    pids: int = 64
    max_output_bytes: int = 5 * 1024 * 1024


@dataclass
class RunOutcome:
    status: RunStatus
    exit_code: int | None = None
    duration_ms: int = 0
    tests: list[dict] = field(default_factory=list)
    collection_errors: list[dict] = field(default_factory=list)
    output_tail: str = ""

    def _count(self, *outcomes: str) -> int:
        return sum(1 for t in self.tests if t.get("outcome") in outcomes)

    @property
    def passed(self) -> int:
        return self._count("passed")

    @property
    def failed(self) -> int:
        return self._count("failed")

    @property
    def errors(self) -> int:
        return self._count("error")

    @property
    def skipped(self) -> int:
        return self._count("skipped")

    @property
    def total(self) -> int:
        return len(self.tests)


def marker(token: str) -> str:
    return f"@@RESULT-{token}@@"


def parse_marker(text: str, token: str) -> dict | None:
    """Достаёт JSON-результат, напечатанный скриптом внутри контейнера (берётся последний)."""
    mark = marker(token)
    idx = text.rfind(mark)
    if idx < 0:
        return None
    line = text[idx + len(mark):].split("\n", 1)[0]
    try:
        data = json.loads(line)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def strip_marker(text: str, token: str) -> str:
    return re.sub(re.escape(marker(token)) + r".*", "", text)


def outcome_from_result(result: dict, exit_code: int | None, duration_ms: int,
                        output_tail: str) -> RunOutcome:
    tests = [t for t in result.get("tests", []) if isinstance(t, dict)]
    collection_errors = [e for e in result.get("collection_errors", []) if isinstance(e, dict)]
    if collection_errors:
        status = RunStatus.COLLECTION_ERROR
    elif not tests:
        status = RunStatus.NO_TESTS
    elif any(t.get("outcome") in ("failed", "error") for t in tests):
        status = RunStatus.FAILED
    else:
        status = RunStatus.PASSED
    return RunOutcome(status, exit_code, duration_ms, tests, collection_errors, output_tail)
