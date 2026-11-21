"""Pruebas de API v1 (CRUD, control de derechos, bloqueo de Fase 1, logs, overview, settings)."""

import uuid
from datetime import UTC, datetime, timedelta

from app.core.config import get_settings

API = "/api/v1"


def uid() -> str:
    return uuid.uuid4().hex[:8]


def iso(delta_days: int) -> str:
    return (datetime.now(UTC) + timedelta(days=delta_days)).isoformat()


def make_channel(client, **over):
    body = {"name": f"Canal {uid()}", "platform": "youtube_shorts", "topic": "Pruebas"}
    body.update(over)
    response = client.post(f"{API}/channels", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def make_rights(client, valid=True, **over):
    body = {
        "holder_name": f"Titular {uid()}",
        "evidence_ref": f"evid-{uid()}",
        "scope": "Clips cortos",
        "allowed_platforms": ["youtube_shorts"],
        "verification_status": "verified" if valid else "pending",
        "valid_from": iso(-10),
        "valid_until": iso(100),
    }
    body.update(over)
    response = client.post(f"{API}/rights", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def make_source(client, rights_id=None, **over):
    body = {"name": f"Fuente {uid()}", "source_type": "demo", "creator_name": "Creador"}
    if rights_id:
        body["rights_id"] = rights_id
    body.update(over)
    response = client.post(f"{API}/sources", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def make_job(client, **over):
    body = {"job_type": "demo_pipeline"}
    body.update(over)
    response = client.post(f"{API}/jobs", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def set_status(client, job_id, status, **extra):
    return client.patch(f"{API}/jobs/{job_id}/status", json={"status": status, **extra})


def warning_logs(client, entity_id):
    response = client.get(f"{API}/logs", params={"level": "warning", "entity_id": entity_id})
    assert response.status_code == 200
    return response.json()


# --- channels ----------------------------------------------------------------------------
def test_channels_crud_and_filters(client):
    tag = uid()
    channel = make_channel(client, name=f"Gaming {tag}", platform="tiktok", topic="GTA")
    assert channel["slug"] == f"gaming-{tag}"
    assert channel["language"] == "es" and channel["status"] == "active"

    assert client.post(f"{API}/channels", json={**channel, "name": "x"}).status_code == 409

    found = client.get(f"{API}/channels", params={"q": tag, "platform": "tiktok"}).json()
    assert [c["id"] for c in found] == [channel["id"]]
    assert client.get(f"{API}/channels", params={"q": tag, "platform": "other"}).json() == []

    assert client.get(f"{API}/channels/{channel['id']}").json()["name"] == f"Gaming {tag}"
    assert client.get(f"{API}/channels/{uuid.uuid4()}").status_code == 404

    patched = client.patch(
        f"{API}/channels/{channel['id']}", json={"topic": "Nuevo", "status": "paused"}
    ).json()
    assert patched["topic"] == "Nuevo" and patched["status"] == "paused"
    assert client.patch(f"{API}/channels/{channel['id']}", json={"slug": "x"}).status_code == 422


def test_channel_archive_and_validation(client):
    channel = make_channel(client)
    archived = client.post(f"{API}/channels/{channel['id']}/archive").json()
    assert archived["status"] == "archived" and archived["archived_at"]
    assert client.post(f"{API}/channels/{channel['id']}/archive").status_code == 409
    bad = {"name": "x", "platform": "tiktok", "topic": "t", "status": "archived"}
    assert client.post(f"{API}/channels", json=bad).status_code == 422
    listed = client.get(f"{API}/channels", params={"status": "archived"}).json()
    assert channel["id"] in [c["id"] for c in listed]


# --- rights ------------------------------------------------------------------------------
def test_rights_crud_and_computed_validity(client):
    good = make_rights(client)
    pending = make_rights(client, valid=False)
    expired_by_date = make_rights(client, valid_until=iso(-1), valid_from=iso(-30))
    assert good["is_currently_valid"] is True
    assert pending["is_currently_valid"] is False
    assert expired_by_date["is_currently_valid"] is False

    verified = client.get(f"{API}/rights", params={"verification_status": "verified"}).json()
    assert good["id"] in [r["id"] for r in verified]
    assert pending["id"] not in [r["id"] for r in verified]

    patched = client.patch(
        f"{API}/rights/{pending['id']}",
        json={"verification_status": "verified", "valid_until": iso(50)},
    ).json()
    assert patched["is_currently_valid"] is True
    assert client.get(f"{API}/rights/{uuid.uuid4()}").status_code == 404


def test_rights_validation(client):
    base = {"holder_name": "h", "evidence_ref": "e", "scope": "s"}
    reversed_dates = {**base, "valid_from": iso(10), "valid_until": iso(1)}
    assert client.post(f"{API}/rights", json=reversed_dates).status_code == 422
    assert (
        client.post(f"{API}/rights", json={**base, "allowed_platforms": ["x"]}).status_code == 422
    )
    assert (
        client.post(f"{API}/rights", json={**base, "valid_from": "2030-01-01"}).status_code == 422
    )
    rights = make_rights(client, valid_from=iso(0), valid_until=iso(5))
    response = client.patch(f"{API}/rights/{rights['id']}", json={"valid_until": iso(-5)})
    assert response.status_code == 422


# --- sources -----------------------------------------------------------------------------
def test_sources_crud_filters_and_authorization(client):
    rights = make_rights(client)
    authorized = make_source(client, rights["id"], name=f"Con permiso {uid()}")
    bare = make_source(client, name=f"Sin permiso {uid()}")
    assert authorized["effective_authorization"]["authorized"] is True
    assert authorized["rights"]["id"] == rights["id"]
    assert bare["effective_authorization"]["authorized"] is False
    assert "Sin permiso" in bare["effective_authorization"]["reason"]

    by_rights = client.get(f"{API}/sources", params={"rights_id": rights["id"]}).json()
    assert [s["id"] for s in by_rights] == [authorized["id"]]
    by_q = client.get(f"{API}/sources", params={"q": bare["name"], "source_type": "demo"}).json()
    assert [s["id"] for s in by_q] == [bare["id"]]

    got = client.get(f"{API}/sources/{bare['id']}")
    assert got.status_code == 200
    assert client.get(f"{API}/sources/{uuid.uuid4()}").status_code == 404

    patched = client.patch(
        f"{API}/sources/{bare['id']}", json={"rights_id": rights["id"], "description": "d"}
    ).json()
    assert patched["effective_authorization"]["authorized"] is True

    missing_rights = {"name": "x", "source_type": "demo", "creator_name": "c"}
    missing_rights["rights_id"] = str(uuid.uuid4())
    assert client.post(f"{API}/sources", json=missing_rights).status_code == 404


def test_source_archive_and_blocked_not_authorized(client):
    rights = make_rights(client)
    source = make_source(client, rights["id"])
    blocked = client.patch(f"{API}/sources/{source['id']}", json={"status": "blocked"}).json()
    assert blocked["effective_authorization"]["authorized"] is False
    archived = client.post(f"{API}/sources/{source['id']}/archive").json()
    assert archived["status"] == "archived" and archived["archived_at"]
    assert client.post(f"{API}/sources/{source['id']}/archive").status_code == 409


def test_source_file_validation_hash_and_duplicates(client):
    for bad in ("../secret.txt", "incoming/../../x.bin", "C:\\Windows\\win.ini"):
        body = {"name": "x", "source_type": "local_file", "creator_name": "c", "file_path": bad}
        assert client.post(f"{API}/sources", json=body).status_code == 422, bad

    folder = get_settings().storage_root / "incoming"
    target = folder / f"test-{uid()}.bin"
    target.write_bytes(b"contenido de prueba")
    try:
        rel = f"incoming/{target.name}"
        body = {"name": f"Archivo {uid()}", "source_type": "local_file", "creator_name": "c"}
        created = client.post(f"{API}/sources", json={**body, "file_path": rel})
        assert created.status_code == 201, created.text
        data = created.json()
        assert data["file_path"] == rel
        assert len(data["sha256_checksum"]) == 64
        assert data["file_size_bytes"] == len(b"contenido de prueba")
        dup = client.post(f"{API}/sources", json={**body, "name": "otro", "file_path": rel})
        assert dup.status_code == 409
        # archivar libera el checksum para nuevos registros
        client.post(f"{API}/sources/{data['id']}/archive")
        assert (
            client.post(
                f"{API}/sources", json={**body, "name": "otro", "file_path": rel}
            ).status_code
            == 201
        )
    finally:
        target.unlink(missing_ok=True)


# --- jobs --------------------------------------------------------------------------------
def test_jobs_crud_and_filters(client):
    channel = make_channel(client)
    rights = make_rights(client)
    source = make_source(client, rights["id"])
    job = make_job(client, channel_id=channel["id"], source_id=source["id"], priority=3)
    assert job["status"] == "received" and job["progress"] == 0

    assert client.get(f"{API}/jobs/{job['id']}").json()["priority"] == 3
    listed = client.get(
        f"{API}/jobs",
        params={"status": "received", "channel_id": channel["id"], "source_id": source["id"]},
    ).json()
    assert [j["id"] for j in listed] == [job["id"]]
    assert (
        client.get(f"{API}/jobs", params={"channel_id": channel["id"], "status": "error"}).json()
        == []
    )
    assert client.get(f"{API}/jobs/{uuid.uuid4()}").status_code == 404
    assert (
        client.post(
            f"{API}/jobs", json={"job_type": "demo_pipeline", "channel_id": str(uuid.uuid4())}
        ).status_code
        == 404
    )
    assert client.post(f"{API}/jobs", json={"job_type": "nope"}).status_code == 422


def test_job_full_pipeline_with_valid_rights_never_publishes(client):
    rights = make_rights(client)
    source = make_source(client, rights["id"])
    job = make_job(client, source_id=source["id"])
    for target in ("analyzing", "candidate", "editing", "review", "approved", "scheduled"):
        response = set_status(client, job["id"], target)
        assert response.status_code == 200, (target, response.text)
    current = client.get(f"{API}/jobs/{job['id']}").json()
    assert current["status"] == "scheduled"
    assert current["started_at"] and current["completed_at"] is None

    blocked = set_status(client, job["id"], "published")
    assert blocked.status_code == 409
    assert "Fase 1" in blocked.json()["detail"]
    assert client.get(f"{API}/jobs/{job['id']}").json()["status"] == "scheduled"
    events = {log["event"] for log in warning_logs(client, job["id"])}
    assert "job.publish_blocked" in events


def test_publish_blocked_from_any_state(client):
    job = make_job(client)
    response = set_status(client, job["id"], "published")
    assert response.status_code == 409
    assert "deshabilitada" in response.json()["detail"]
    assert client.get(f"{API}/jobs/{job['id']}").json()["status"] == "received"


def test_rights_guard_blocks_without_rights_with_warning_log(client):
    source = make_source(client)  # sin Rights
    job = make_job(client, source_id=source["id"])
    response = set_status(client, job["id"], "analyzing")
    assert response.status_code == 409
    assert "derechos" in response.json()["detail"]
    assert client.get(f"{API}/jobs/{job['id']}").json()["status"] == "received"
    logs = warning_logs(client, job["id"])
    assert [log["event"] for log in logs] == ["job.rights_blocked"]
    assert logs[0]["metadata_json"]["to_status"] == "analyzing"


def test_rights_guard_blocks_expired_pending_and_revoked(client):
    cases = [
        make_rights(client, verification_status="expired"),
        make_rights(client, valid=False),
        make_rights(client, verification_status="revoked"),
        make_rights(client, valid_from=iso(-30), valid_until=iso(-1)),
    ]
    for rights in cases:
        source = make_source(client, rights["id"])
        job = make_job(client, source_id=source["id"])
        assert set_status(client, job["id"], "analyzing").status_code == 409


def test_rights_guard_applies_to_later_stages_when_rights_lapse(client):
    rights = make_rights(client)
    source = make_source(client, rights["id"])
    job = make_job(client, source_id=source["id"])
    for target in ("analyzing", "candidate"):
        assert set_status(client, job["id"], target).status_code == 200
    client.patch(f"{API}/rights/{rights['id']}", json={"verification_status": "revoked"})
    assert set_status(client, job["id"], "editing").status_code == 409
    # estados no protegidos siguen disponibles (p. ej. rechazar)
    assert set_status(client, job["id"], "rejected").status_code == 200


def test_job_without_source_is_not_rights_guarded(client):
    job = make_job(client)
    assert set_status(client, job["id"], "analyzing").status_code == 200


def test_invalid_transitions_and_error_flow(client):
    job = make_job(client)
    assert set_status(client, job["id"], "received").status_code == 409
    assert set_status(client, job["id"], "approved").status_code == 409
    assert set_status(client, job["id"], "review").status_code == 409

    failed = set_status(client, job["id"], "error", error_message="Fallo de prueba", progress=40)
    data = failed.json()
    assert data["status"] == "error" and data["error_message"] == "Fallo de prueba"
    assert data["progress"] == 40 and data["completed_at"]

    retried = set_status(client, job["id"], "received").json()
    assert retried["error_message"] is None and retried["progress"] == 0
    assert retried["completed_at"] is None

    assert set_status(client, job["id"], "rejected").json()["completed_at"]
    assert set_status(client, job["id"], "analyzing").status_code == 409  # terminal
    assert set_status(client, job["id"], "error", progress=101).status_code == 422


def test_status_changes_are_logged(client):
    job = make_job(client)
    set_status(client, job["id"], "analyzing")
    logs = client.get(
        f"{API}/logs", params={"entity_type": "processing_job", "entity_id": job["id"]}
    ).json()
    assert {"job.created", "job.status_changed"} <= {log["event"] for log in logs}


def test_simulate_runs_safe_background_flow(client):
    rights = make_rights(client)
    source = make_source(client, rights["id"])
    job = make_job(client, source_id=source["id"])
    response = client.post(f"{API}/jobs/{job['id']}/simulate")
    assert response.status_code == 202
    assert response.json()["status"] == "analyzing"
    final = client.get(f"{API}/jobs/{job['id']}").json()
    assert final["status"] == "candidate" and final["progress"] == 100
    assert client.post(f"{API}/jobs/{job['id']}/simulate").status_code == 409


def test_simulate_respects_rights_guard(client):
    source = make_source(client)
    job = make_job(client, source_id=source["id"])
    assert client.post(f"{API}/jobs/{job['id']}/simulate").status_code == 409
    assert client.get(f"{API}/jobs/{job['id']}").json()["status"] == "received"
    assert warning_logs(client, job["id"])


# --- logs / overview / settings ----------------------------------------------------------
def test_logs_filters_and_limit(client):
    channel = make_channel(client)
    logs = client.get(
        f"{API}/logs", params={"component": "channel_service", "entity_id": channel["id"]}
    ).json()
    assert len(logs) == 1 and logs[0]["event"] == "channel.created"
    assert client.get(f"{API}/logs", params={"limit": 1}).json().__len__() == 1
    assert client.get(f"{API}/logs", params={"limit": 0}).status_code == 422
    assert client.get(f"{API}/logs", params={"level": "bogus"}).status_code == 422


def test_logs_never_store_secrets(client):
    make_job(client, input_payload={"note": "ok"})
    text = client.get(f"{API}/logs", params={"limit": 500}).text.lower()
    assert get_settings().postgres_password.get_secret_value().lower() not in text


def test_overview_counts_and_health(client):
    before = client.get(f"{API}/overview").json()
    make_channel(client)
    archived = make_channel(client)
    client.post(f"{API}/channels/{archived['id']}/archive")
    make_source(client)
    make_job(client)
    after = client.get(f"{API}/overview").json()
    assert after["channels"]["total"] == before["channels"]["total"] + 2
    assert after["channels"]["active"] == before["channels"]["active"] + 1
    assert after["channels"]["archived"] == before["channels"]["archived"] + 1
    assert after["sources_by_status"]["registered"] == before["sources_by_status"]["registered"] + 1
    assert after["jobs_by_status"]["received"] == before["jobs_by_status"]["received"] + 1
    assert 5 <= len(after["recent_logs"]) <= 10
    assert after["health"]["status"] == "ok"
    assert set(after["health"]["checks"]) == {"database", "redis", "storage"}


def test_settings_public_exposes_no_secrets(client):
    response = client.get(f"{API}/settings")
    assert response.status_code == 200
    data = response.json()
    text = response.text.lower()
    assert get_settings().postgres_password.get_secret_value().lower() not in text
    assert "password" not in text and "secret" not in text and "token" not in text
    assert data["api_host"] == "127.0.0.1"
    assert set(data["integrations"]) == {"mcp", "ffmpeg", "whisper", "n8n", "publishing"}
    assert data["integrations"]["publishing"]["status"] == "disabled"
    assert set(data["storage"]["folders"]) == {"incoming", "processing", "completed", "archive"}
    assert str(get_settings().storage_root).lower() not in text


def test_registered_endpoints(client):
    paths = set(client.get("/openapi.json").json()["paths"])
    expected = {
        "/api/v1/health",
        "/api/v1/overview",
        "/api/v1/settings",
        "/api/v1/channels",
        "/api/v1/channels/{channel_id}",
        "/api/v1/channels/{channel_id}/archive",
        "/api/v1/rights",
        "/api/v1/rights/{rights_id}",
        "/api/v1/sources",
        "/api/v1/sources/{source_id}",
        "/api/v1/sources/{source_id}/archive",
        "/api/v1/jobs",
        "/api/v1/jobs/{job_id}",
        "/api/v1/jobs/{job_id}/status",
        "/api/v1/jobs/{job_id}/simulate",
        "/api/v1/logs",
    }
    assert expected <= paths
