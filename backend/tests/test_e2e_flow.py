"""Escenario integrado de la Fase 1 (API + servicios + PostgreSQL + Redis reales).

Corre dentro de la transacción aislada de conftest: nada queda en la base.
"""

from .test_api import (
    API,
    iso,
    make_channel,
    make_job,
    make_rights,
    make_source,
    set_status,
    uid,
)


def _events(client, **params):
    response = client.get(f"{API}/logs", params={"limit": 500, **params})
    assert response.status_code == 200
    return response.json()


def test_phase1_end_to_end_flow(client):
    overview_before = client.get(f"{API}/overview").json()

    # a) salud de dependencias
    health = client.get(f"{API}/health").json()
    assert health["status"] == "ok"
    for name in ("database", "redis", "storage"):
        assert health["checks"][name]["status"] == "ok", name

    # b) canal: crear, editar y verlo en el listado
    tag = uid()
    channel = make_channel(client, name=f"E2E {tag}", platform="tiktok", topic="Inicial")
    edited = client.patch(
        f"{API}/channels/{channel['id']}", json={"topic": "Editado", "status": "paused"}
    )
    assert edited.status_code == 200
    listed = client.get(f"{API}/channels", params={"q": tag}).json()
    assert [(c["id"], c["topic"], c["status"]) for c in listed] == [
        (channel["id"], "Editado", "paused")
    ]

    # c) dos Rights: uno verificado vigente y uno vencido
    valid_rights = make_rights(client, holder_name=f"Vigente {tag}", allowed_platforms=["tiktok"])
    expired_rights = make_rights(
        client,
        holder_name=f"Vencido {tag}",
        verification_status="expired",
        valid_from=iso(-400),
        valid_until=iso(-10),
    )
    assert valid_rights["is_currently_valid"] is True
    assert expired_rights["is_currently_valid"] is False

    # d) dos Sources, una por permiso
    good_source = make_source(client, valid_rights["id"], name=f"Fuente vigente {tag}")
    bad_source = make_source(client, expired_rights["id"], name=f"Fuente vencida {tag}")
    assert good_source["effective_authorization"]["authorized"] is True
    assert bad_source["effective_authorization"]["authorized"] is False

    # e) job sobre la fuente vencida: simular y analizar -> 409 + warning
    blocked_job = make_job(client, channel_id=channel["id"], source_id=bad_source["id"])
    simulate = client.post(f"{API}/jobs/{blocked_job['id']}/simulate")
    assert simulate.status_code == 409
    assert "derechos" in simulate.json()["detail"]
    analyze = set_status(client, blocked_job["id"], "analyzing")
    assert analyze.status_code == 409
    assert client.get(f"{API}/jobs/{blocked_job['id']}").json()["status"] == "received"
    warnings = _events(client, level="warning", entity_id=blocked_job["id"])
    assert [w["event"] for w in warnings] == ["job.rights_blocked", "job.rights_blocked"]
    assert all(w["component"] == "job_service" for w in warnings)

    # f) job sobre la fuente válida: simular, avanzar hasta scheduled, published bloqueado
    job = make_job(client, channel_id=channel["id"], source_id=good_source["id"])
    simulated = client.post(f"{API}/jobs/{job['id']}/simulate")
    assert simulated.status_code == 202
    current = client.get(f"{API}/jobs/{job['id']}").json()
    assert current["status"] == "candidate" and current["progress"] == 100
    for target in ("editing", "review", "approved", "scheduled"):
        assert set_status(client, job["id"], target).status_code == 200, target
    published = set_status(client, job["id"], "published")
    assert published.status_code == 409
    assert "Fase 1" in published.json()["detail"]
    assert client.get(f"{API}/jobs/{job['id']}").json()["status"] == "scheduled"

    job_events = [e["event"] for e in _events(client, entity_id=job["id"])]
    assert job_events.count("job.status_changed") == 6  # analyzing, candidate + 4 manuales
    assert "job.simulation_queued" in job_events
    assert "job.publish_blocked" in job_events

    overview = client.get(f"{API}/overview").json()
    jobs_before = overview_before["jobs_by_status"]
    jobs_after = overview["jobs_by_status"]
    assert jobs_after["received"] == jobs_before["received"] + 1
    assert jobs_after["scheduled"] == jobs_before["scheduled"] + 1
    assert jobs_after["published"] == jobs_before["published"]
    assert overview["channels"]["paused"] == overview_before["channels"]["paused"] + 1
    assert (
        overview["sources_by_status"]["registered"]
        == overview_before["sources_by_status"]["registered"] + 2
    )
    assert overview["health"]["status"] == "ok"
    assert overview["recent_logs"][0]["created_at"] >= overview["recent_logs"][-1]["created_at"]

    # g) archivar fuente y canal
    archived_source = client.post(f"{API}/sources/{good_source['id']}/archive").json()
    assert archived_source["status"] == "archived" and archived_source["archived_at"]
    assert archived_source["effective_authorization"]["authorized"] is False
    archived_channel = client.post(f"{API}/channels/{channel['id']}/archive").json()
    assert archived_channel["status"] == "archived" and archived_channel["archived_at"]

    final = client.get(f"{API}/overview").json()
    assert final["channels"]["archived"] == overview_before["channels"]["archived"] + 1
    assert final["sources_by_status"]["archived"] == (
        overview_before["sources_by_status"]["archived"] + 1
    )
    archived_events = {e["event"] for e in _events(client, level="info")}
    assert {"channel.archived", "source.archived"} <= archived_events
