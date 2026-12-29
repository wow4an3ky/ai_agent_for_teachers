from app.sandbox.results import RunOutcome, RunStatus

TESTS_SRC = "from lab1 import add\n\n\ndef test_add():\n    assert add(1, 2) == 3\n"
SOLUTION = b"def add(a, b):\n    return a + b\n"


def passed_outcome() -> RunOutcome:
    return RunOutcome(
        RunStatus.PASSED, 0, 120,
        tests=[{"nodeid": "test_assignment.py::test_add", "outcome": "passed",
                "duration": 0.01, "message": None}],
        output_tail="1 passed",
    )


class FakeRunner:
    """Подмена песочницы: запоминает, что ей передали, и возвращает заданный результат."""

    def __init__(self, outcome: RunOutcome | None = None, boom: bool = False):
        self.outcome = outcome or passed_outcome()
        self.boom = boom
        self.calls: list[dict] = []

    def run_pytest(self, workspace_dir, tests_dir, limits):
        if self.boom:
            raise RuntimeError("docker is down")
        self.calls.append({
            "files": sorted(str(p.relative_to(workspace_dir)).replace("\\", "/")
                            for p in workspace_dir.rglob("*") if p.is_file()),
            "tests": sorted(p.name for p in tests_dir.iterdir()),
            "limits": limits,
        })
        return self.outcome

    def health(self):
        return {"docker_available": True, "image_present": True, "image": "fake", "runtime": None,
                "detail": None}
