from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel
from sqlalchemy import select

from app.api.deps import DbSession
from app.api.schemas import AssignmentOut, SandboxRunOut
from app.core.config import Settings, get_settings
from app.database.models import Assignment, SandboxRun, Submission
from app.sandbox.docker_runner import DockerConfig, DockerRunner
from app.sandbox.results import Limits
from app.services.sandbox_service import (
    MAX_TESTS_BYTES,
    SandboxError,
    run_pending,
    run_submission_tests,
    store_tests,
)

router = APIRouter(tags=["sandbox"])


def get_sandbox_runner() -> DockerRunner:
    s = get_settings()
    return DockerRunner(DockerConfig(image=s.sandbox_image, docker_bin=s.docker_bin,
                                     runtime=s.sandbox_runtime))


def limits_from(s: Settings) -> Limits:
    return Limits(timeout_s=s.sandbox_timeout_seconds, memory_mb=s.sandbox_memory_mb,
                  cpus=s.sandbox_cpus, pids=s.sandbox_pids_limit)


@router.put("/assignments/{assignment_id}/tests", response_model=AssignmentOut)
def upload_tests(assignment_id: int, db: DbSession, file: UploadFile = File(...)):
    """Загружает pytest-файл преподавателя для задания (заменяет предыдущий)."""
    assignment = db.get(Assignment, assignment_id)
    if assignment is None:
        raise HTTPException(404, "Задание не найдено")
    if not (file.filename or "").lower().endswith(".py"):
        raise HTTPException(422, "Нужен файл .py")
    content = file.file.read(MAX_TESTS_BYTES + 1)
    try:
        store_tests(db, assignment, content, Path(get_settings().storage_dir))
    except SandboxError as exc:
        raise HTTPException(422, str(exc)) from exc
    db.refresh(assignment)
    return assignment


@router.post("/submissions/{submission_id}/run-tests", response_model=SandboxRunOut)
def run_tests(submission_id: int, db: DbSession, runner=Depends(get_sandbox_runner)):
    """Запускает тесты задания против этой сдачи в изолированном контейнере."""
    submission = db.get(Submission, submission_id)
    if submission is None:
        raise HTTPException(404, "Сдача не найдена")
    settings = get_settings()
    try:
        return run_submission_tests(
            db, submission, runner, Path(settings.storage_dir), limits_from(settings),
            settings.sandbox_image,
        )
    except SandboxError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/submissions/{submission_id}/runs", response_model=list[SandboxRunOut])
def list_runs(submission_id: int, db: DbSession):
    if db.get(Submission, submission_id) is None:
        raise HTTPException(404, "Сдача не найдена")
    return db.scalars(
        select(SandboxRun).where(SandboxRun.submission_id == submission_id)
        .order_by(SandboxRun.id.desc())
    ).all()


class RunPendingOut(BaseModel):
    total: int
    by_status: dict[str, int]
    failed_submission_ids: list[int]


@router.post("/sandbox/run-pending", response_model=RunPendingOut)
def run_pending_endpoint(
    db: DbSession, limit: int = Query(20, ge=1, le=200), runner=Depends(get_sandbox_runner)
):
    """Запускает тесты для всех принятых сдач, у которых их ещё не было."""
    settings = get_settings()
    summary = run_pending(db, runner, Path(settings.storage_dir), limits_from(settings),
                          limit=limit, image=settings.sandbox_image)
    return RunPendingOut(**summary.__dict__)


@router.get("/sandbox/health")
def sandbox_health(runner=Depends(get_sandbox_runner)):
    """Проверка: доступен ли Docker и собран ли образ песочницы."""
    return runner.health()
