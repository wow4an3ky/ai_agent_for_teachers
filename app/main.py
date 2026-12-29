from fastapi import FastAPI

from app.api import (
    admin,
    assignments,
    attachments,
    groups,
    integrations,
    integrity,
    pipeline,
    reports,
    sandbox,
    students,
    submissions,
)
from app.api.security import BasicAuthMiddleware
from app.core.config import get_settings
from app.core.logging import setup_logging

settings = get_settings()
setup_logging(settings.log_level)

app = FastAPI(title="Academic AI Agent", version="0.1.0")
app.include_router(groups.router)
app.include_router(students.router)
app.include_router(assignments.router)
app.include_router(integrations.router)
app.include_router(submissions.router)
app.include_router(attachments.router)
app.include_router(sandbox.router)
app.include_router(integrity.router)
app.include_router(reports.router)
app.include_router(admin.router)
app.include_router(pipeline.router)
app.add_middleware(BasicAuthMiddleware)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
