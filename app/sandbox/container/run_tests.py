"""Скрипт, который выполняется ВНУТРИ контейнера (монтируется только для чтения в /runner).

Запускает pytest, собирает результаты и печатает одну строку JSON с маркером.
Не импортируется приложением.
"""

import json
import os
import sys

import pytest

MARK = "@@RESULT-" + os.environ.get("RUN_TOKEN", "") + "@@"
MAX_MESSAGE = 600
MAX_TESTS = 300


def short(report) -> str:
    text = getattr(report, "longreprtext", "") or ""
    return text[-MAX_MESSAGE:]


class Collector:
    def __init__(self) -> None:
        self.tests: dict[str, dict] = {}
        self.collection_errors: list[dict] = []

    def pytest_collectreport(self, report) -> None:
        if report.failed:
            self.collection_errors.append({"nodeid": report.nodeid, "message": short(report)})

    def pytest_runtest_logreport(self, report) -> None:
        node = report.nodeid
        if report.when == "call":
            self.tests[node] = {
                "nodeid": node,
                "outcome": report.outcome,
                "duration": round(report.duration, 4),
                "message": short(report) if report.failed else None,
            }
        elif report.when == "setup" and report.outcome != "passed":
            self.tests[node] = {
                "nodeid": node,
                "outcome": "error" if report.failed else "skipped",
                "duration": round(report.duration, 4),
                "message": short(report) if report.failed else None,
            }
        elif report.when == "teardown" and report.failed:
            entry = self.tests.setdefault(node, {"nodeid": node, "duration": 0.0})
            entry["outcome"] = "error"
            entry["message"] = short(report)


def main() -> None:
    tests_path = sys.argv[1]
    collector = Collector()
    code = pytest.main(
        [tests_path, "-p", "no:cacheprovider", "--noconftest", "-q", "--tb=short",
         "--rootdir=/tmp", "--basetemp=/tmp/pytest"],
        plugins=[collector],
    )
    tests = list(collector.tests.values())
    result = {
        "exitcode": int(code),
        "total_tests": len(tests),
        "tests": tests[:MAX_TESTS],
        "collection_errors": collector.collection_errors[:20],
    }
    sys.stdout.flush()
    print("\n" + MARK + json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
