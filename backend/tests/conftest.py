"""Fixtures: cada prueba corre en una transacción exterior que siempre se revierte."""

from contextlib import nullcontext

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.database import engine, get_db
from app.main import app
from app.services.job_dispatcher import BackgroundTaskJobDispatcher, get_job_dispatcher


@pytest.fixture
def db_session():
    connection = engine.connect()
    outer = connection.begin()
    session = Session(
        bind=connection,
        join_transaction_mode="create_savepoint",
        autoflush=False,
        expire_on_commit=False,
    )
    try:
        yield session
    finally:
        session.close()
        outer.rollback()
        connection.close()


@pytest.fixture
def client(db_session):
    def _override_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_job_dispatcher] = lambda: BackgroundTaskJobDispatcher(
        session_factory=lambda: nullcontext(db_session), step_delay=0
    )
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.clear()
