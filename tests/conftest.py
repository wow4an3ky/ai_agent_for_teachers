import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.database.models  # noqa: F401
from app.database.base import Base
from app.database.session import get_db
from app.main import app


def _make_engine(**kwargs):
    engine = create_engine("sqlite://", **kwargs)

    @event.listens_for(engine, "connect")
    def _fk_on(dbapi_conn, _):
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    return engine


@pytest.fixture()
def session():
    """In-memory SQLite для тестов моделей."""
    engine = _make_engine()
    with Session(engine) as s:
        yield s


@pytest.fixture()
def client():
    """TestClient с подменой базы на in-memory SQLite."""
    engine = _make_engine(connect_args={"check_same_thread": False}, poolclass=StaticPool)
    factory = sessionmaker(bind=engine, expire_on_commit=False)

    def override_get_db():
        with factory() as s:
            yield s

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()