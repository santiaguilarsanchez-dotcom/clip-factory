"""Pruebas de salud: requieren PostgreSQL y Redis locales levantados."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect

from app.core.database import engine
from app.main import app

EXPECTED_TABLES = {"channels", "rights", "sources", "processing_jobs", "system_logs"}


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def test_health_ok(client):
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["version"] == "0.2.0"
    assert body["environment"]
    assert body["checks"]["database"]["status"] == "ok"
    assert body["checks"]["redis"]["status"] == "ok"
    assert body["checks"]["storage"]["status"] == "ok"
    assert set(body["checks"]["storage"]["directories"]) == {
        "incoming",
        "processing",
        "completed",
        "archive",
    }


def test_health_does_not_leak_secrets(client):
    text = client.get("/api/v1/health").text.lower()
    assert "password" not in text
    assert "clip_factory_local_dev" not in text


def test_cors_allows_only_configured_origins(client):
    headers = {"Access-Control-Request-Method": "GET"}
    allowed = client.options(
        "/api/v1/health", headers={**headers, "Origin": "http://127.0.0.1:5173"}
    )
    assert allowed.headers.get("access-control-allow-origin") == "http://127.0.0.1:5173"
    denied = client.options("/api/v1/health", headers={**headers, "Origin": "http://evil.example"})
    assert "access-control-allow-origin" not in denied.headers


def test_tables_exist():
    tables = set(inspect(engine).get_table_names())
    assert EXPECTED_TABLES <= tables
