from sqlalchemy import select

from app.database.models import Assignment, ProcessingEvent, SandboxRun, Submission
from app.database.models.enums import EmailAuthStatus
from app.sandbox.results import Limits, RunOutcome, RunStatus
from app.services.sandbox_service import (
    SandboxError,
    run_pending,
    run_submission_tests,
    store_tests,
    validate_tests_source,
)
from app.services.submission_processing import process_pending
from tests.stage5.helpers import FakeGmail, add_email, make_world
from tests.stage6.builders import make_docx, make_zip
from tests.stage7.helpers import SOLUTION, TESTS_SRC, FakeRunner

LIMITS = Limits(timeout_s=7, memory_mb=99)


def prepare(session, tmp_path, files=None, with_tests=True, auth=EmailAuthStatus.VERIFIED):
    make_world(session)
    gmail = FakeGmail()
    gmail.add("m1", files={"lab1.py": SOLUTION} if files is None else files)
    add_email(session, "m1", auth=auth)
    process_pending(session, gmail, tmp_path)
    assignment = session.scalar(select(Assignment))
    if with_tests:
        store_tests(session, assignment, TESTS_SRC.encode(), tmp_path)
    return session.scalar(select(Submission))


def test_run_saves_result_passes_limits_and_cleans_up(session, tmp_path):
    sub = prepare(session, tmp_path)
    runner = FakeRunner()
    run = run_submission_tests(session, sub, runner, tmp_path, LIMITS, image="img:1")

    assert run.status == RunStatus.PASSED
    assert (run.passed, run.failed, run.total, run.duration_ms) == (1, 0, 1, 120)
    assert run.image == "img:1"
    assert run.tests_sha256 == session.scalar(select(Assignment)).tests_sha256
    call = runner.calls[0]
    assert call["files"] == ["lab1.py"] and call["tests"] == ["test_assignment.py"]
    assert call["limits"] is LIMITS
    assert list((tmp_path / "sandbox_tmp").iterdir()) == []  # рабочая папка удалена
    events = [e for e in session.scalars(select(ProcessingEvent)) if e.stage == "run_tests"]
    assert events and events[0].status == "passed"


def test_assignment_without_tests_is_rejected(session, tmp_path):
    sub = prepare(session, tmp_path, with_tests=False)
    try:
        run_submission_tests(session, sub, FakeRunner(), tmp_path, LIMITS)
    except SandboxError as exc:
        assert "нет тестов" in str(exc)
    else:
        raise AssertionError("ожидалась SandboxError")


def test_submission_without_python_files_is_no_solution_and_runner_not_called(session, tmp_path):
    sub = prepare(session, tmp_path, files={"report.docx": make_docx(["Текст"])})
    runner = FakeRunner()
    run = run_submission_tests(session, sub, runner, tmp_path, LIMITS)
    assert run.status == RunStatus.NO_SOLUTION and runner.calls == []


def test_zip_with_top_folder_is_flattened(session, tmp_path):
    z = make_zip({"project/lab1.py": SOLUTION, "project/conftest.py": b"evil"})
    sub = prepare(session, tmp_path, files={"work.zip": z})
    runner = FakeRunner()
    run_submission_tests(session, sub, runner, tmp_path, LIMITS)
    assert runner.calls[0]["files"] == ["lab1.py"]


def test_runner_crash_is_recorded_not_raised(session, tmp_path):
    sub = prepare(session, tmp_path)
    run = run_submission_tests(session, sub, FakeRunner(boom=True), tmp_path, LIMITS)
    assert run.status == RunStatus.RUNNER_ERROR and run.output_tail == "RuntimeError"


def test_long_messages_are_trimmed(session, tmp_path):
    sub = prepare(session, tmp_path)
    outcome = RunOutcome(RunStatus.FAILED, 1, 5, tests=[
        {"nodeid": "a", "outcome": "failed", "duration": 0.1, "message": "x" * 5000}])
    run = run_submission_tests(session, sub, FakeRunner(outcome), tmp_path, LIMITS)
    assert len(run.report_json["tests"][0]["message"]) == 600
    assert (run.failed, run.status) == (1, RunStatus.FAILED)


def test_multiple_runs_are_kept_as_history(session, tmp_path):
    sub = prepare(session, tmp_path)
    run_submission_tests(session, sub, FakeRunner(), tmp_path, LIMITS)
    run_submission_tests(session, sub, FakeRunner(), tmp_path, LIMITS)
    assert len(session.scalars(select(SandboxRun)).all()) == 2


# ---------------------------------------------------------------- пакетный запуск
def test_run_pending_runs_once_per_submission(session, tmp_path):
    prepare(session, tmp_path)
    runner = FakeRunner()
    first = run_pending(session, runner, tmp_path, LIMITS)
    assert (first.total, first.by_status) == (1, {"passed": 1})
    assert run_pending(session, runner, tmp_path, LIMITS).total == 0
    assert len(runner.calls) == 1


def test_run_pending_skips_unverified_and_assignments_without_tests(session, tmp_path):
    prepare(session, tmp_path, auth=EmailAuthStatus.FAILED)  # needs_identity_check
    assert run_pending(session, FakeRunner(), tmp_path, LIMITS).total == 0


def test_run_pending_skips_assignment_without_tests(session, tmp_path):
    prepare(session, tmp_path, with_tests=False)
    assert run_pending(session, FakeRunner(), tmp_path, LIMITS).total == 0


# ---------------------------------------------------------------- проверка файла с тестами
def reject(content: bytes) -> str:
    try:
        validate_tests_source(content)
    except SandboxError as exc:
        return str(exc)
    raise AssertionError("ожидалась SandboxError")


def test_validate_tests_source():
    assert "def test_add" in validate_tests_source(TESTS_SRC.encode())
    assert "Синтаксическая" in reject(b"def test_x(:\n    pass")
    assert "нет ни одной функции" in reject(b"def helper():\n    pass\n")
    assert "UTF-8" in reject("def test_x(): pass".encode("cp1251") + b"\xff\xfe")
    assert "слишком большой" in reject(b"#" * 300_000)


def test_store_tests_replaces_previous_version(session, tmp_path):
    prepare(session, tmp_path)
    a = session.scalar(select(Assignment))
    old = a.tests_sha256
    store_tests(session, a, b"def test_other():\n    assert True\n", tmp_path)
    a = session.scalar(select(Assignment))
    assert a.tests_sha256 != old
    assert "test_other" in (tmp_path / a.tests_path).read_text(encoding="utf-8")
