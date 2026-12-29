from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.core.config import get_settings
from app.database.models import (
    Assignment,
    EvaluationResult,
    PipelineRun,
    Submission,
)
from app.database.models.enums import SubmissionStatus
from app.integrity.config import IntegrityConfig
from app.services.pipeline import run_pipeline
from app.services.sandbox_service import store_tests
from tests.stage5.helpers import FakeGmail, make_world
from tests.stage7.helpers import SOLUTION, TESTS_SRC, FakeRunner

STEPS = ["gmail_sync", "process_emails", "extract_files", "run_tests", "integrity", "grades"]


class FlakyGmail(FakeGmail):
    """Первые fail_times обращений к списку писем завершаются ошибкой сети."""

    def __init__(self, fail_times: int):
        super().__init__()
        self.fail_times = fail_times
        self.calls = 0

    def list_message_ids(self, query, max_results):
        self.calls += 1
        if self.calls <= self.fail_times:
            raise ConnectionError("временный сбой сети")
        return super().list_message_ids(query, max_results)


class UnhealthyRunner(FakeRunner):
    def health(self):
        return {"docker_available": False, "image_present": False, "image": "x", "runtime": None,
                "detail": "Docker не запущен"}


def prepare(session, tmp_path, gmail=None):
    make_world(session)
    store_tests(session, session.scalar(select(Assignment)), TESTS_SRC.encode(), tmp_path)
    gmail = gmail or FakeGmail()
    gmail.add("m1", "LAB-01 Иванов", {"lab1.py": SOLUTION}, "ivan@example.com")
    return gmail


def run(session, tmp_path, gmail, runner=None, sleep=lambda s: None, **kw):
    return run_pipeline(
        session, storage_dir=tmp_path, gmail_client=gmail,
        runner=runner if runner is not None else FakeRunner(), settings=get_settings(),
        integrity_cfg=IntegrityConfig(), sleep=sleep, **kw)


def counts(result):
    return {s.name: s.counts for s in result.steps}


def test_full_pass_turns_a_letter_into_a_graded_submission(session, tmp_path):
    gmail = prepare(session, tmp_path)
    result = run(session, tmp_path, gmail)

    assert result.status == "ok" and [s.name for s in result.steps] == STEPS
    assert all(s.ok and not s.skipped for s in result.steps)
    c = counts(result)
    assert c["gmail_sync"]["created"] == 1 and c["process_emails"]["processed"] == 1
    assert c["run_tests"]["total"] == 1 and c["integrity"]["analyzed"] == 1
    assert c["grades"]["computed"] == 1

    sub = session.scalar(select(Submission))
    assert sub.status == SubmissionStatus.REGISTERED and sub.integrity_analyzed_at is not None
    assert session.scalar(select(EvaluationResult)).score == 100.0
    row = session.scalar(select(PipelineRun))
    assert row.status == "ok" and row.finished_at and [s["name"] for s in row.steps_json] == STEPS


def test_second_pass_changes_nothing(session, tmp_path):
    gmail = prepare(session, tmp_path)
    run(session, tmp_path, gmail)
    c = counts(run(session, tmp_path, gmail))
    assert c["gmail_sync"]["created"] == 0 and c["gmail_sync"]["skipped"] == 1
    assert c["process_emails"]["processed"] == 0 and c["run_tests"]["total"] == 0
    assert c["integrity"]["analyzed"] == 0
    assert (c["grades"]["computed"], c["grades"]["unchanged"]) == (0, 1)
    assert len(session.scalars(select(EvaluationResult)).all()) == 1


def test_transient_gmail_errors_are_retried_with_growing_pauses(session, tmp_path):
    gmail = prepare(session, tmp_path, FlakyGmail(fail_times=2))
    sleeps = []
    result = run(session, tmp_path, gmail, sleep=sleeps.append)
    assert result.status == "ok" and gmail.calls == 3 and sleeps == [1.0, 2.0]
    assert counts(result)["gmail_sync"]["created"] == 1


def test_one_failed_step_does_not_stop_the_others(session, tmp_path):
    gmail = prepare(session, tmp_path, FlakyGmail(fail_times=99))
    result = run(session, tmp_path, gmail)
    sync = result.steps[0]
    assert result.status == "partial" and not sync.ok and "ConnectionError" in sync.error
    assert all(s.ok for s in result.steps[1:])
    row = session.scalar(select(PipelineRun))
    assert row.status == "partial" and "gmail_sync" in row.error


def test_missing_gmail_skips_mail_steps_but_runs_the_rest(session, tmp_path):
    prepare(session, tmp_path)
    result = run(session, tmp_path, None)
    skipped = {s.name for s in result.steps if s.skipped}
    assert skipped == {"gmail_sync", "process_emails"} and result.status == "ok"


def test_unavailable_sandbox_skips_tests_with_reason(session, tmp_path):
    gmail = prepare(session, tmp_path)
    result = run(session, tmp_path, gmail, runner=UnhealthyRunner())
    step = next(s for s in result.steps if s.name == "run_tests")
    assert step.skipped and "Docker не запущен" in step.counts["reason"]
    assert result.status == "ok"


def test_only_one_pipeline_runs_at_a_time(session, tmp_path):
    gmail = prepare(session, tmp_path)
    session.add(PipelineRun(trigger="worker", status="running"))
    session.commit()
    result = run(session, tmp_path, gmail)
    assert result.status == "skipped" and result.run_id is None
    assert len(session.scalars(select(PipelineRun)).all()) == 1
    assert session.scalars(select(Submission)).all() == []  # ничего не обработано


def test_stale_running_marker_does_not_block(session, tmp_path):
    gmail = prepare(session, tmp_path)
    session.add(PipelineRun(trigger="worker", status="running",
                            started_at=datetime.now(UTC) - timedelta(hours=2)))
    session.commit()
    assert run(session, tmp_path, gmail).status == "ok"
