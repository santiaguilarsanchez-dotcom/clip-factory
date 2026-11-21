"""Transcripts, clips y guardián de plataforma (allowed_platforms)."""

import uuid
from types import SimpleNamespace

import pytest
from sqlalchemy.exc import IntegrityError

from app.models import Clip
from app.services.rights_service import check_platform_allowed, validate_rights_for_channel

from .test_api import (
    API,
    iso,
    make_channel,
    make_job,
    make_rights,
    make_source,
    set_status,
    uid,
    warning_logs,
)


def make_transcript(client, source_id, **over):
    body = {
        "source_id": source_id,
        "language": "es",
        "model_name": "demo-model",
        "full_text": "hola mundo",
        "segments": [
            {"start": 0, "end": 1.5, "text": "hola"},
            {"start": 1.5, "end": 3, "text": "mundo"},
        ],
        "duration_seconds": 3.0,
    }
    body.update(over)
    response = client.post(f"{API}/transcripts", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def make_clip(client, source_id, **over):
    body = {"source_id": source_id, "title": f"Clip {uid()}", "start_sec": 1, "end_sec": 9}
    body.update(over)
    response = client.post(f"{API}/clips", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def approve(client, clip_id):
    return client.patch(f"{API}/clips/{clip_id}", json={"status": "approved"})


# --- transcripts -------------------------------------------------------------------------
def test_transcripts_crud_and_filter(client):
    source = make_source(client)
    other = make_source(client)
    job = make_job(client, source_id=source["id"])
    transcript = make_transcript(client, source["id"], job_id=job["id"])
    make_transcript(client, other["id"])
    assert transcript["status"] == "completed" and transcript["job_id"] == job["id"]
    assert transcript["segments"][1] == {"start": 1.5, "end": 3.0, "text": "mundo"}

    listed = client.get(f"{API}/transcripts", params={"source_id": source["id"]}).json()
    assert [t["id"] for t in listed] == [transcript["id"]]
    got = client.get(f"{API}/transcripts/{transcript['id']}").json()
    assert got["full_text"] == "hola mundo"
    assert client.get(f"{API}/transcripts/{uuid.uuid4()}").status_code == 404


def test_transcript_validation(client):
    source = make_source(client)
    base = {"source_id": source["id"], "model_name": "m", "full_text": "t"}
    bad_segment = {**base, "segments": [{"start": 5, "end": 1, "text": "x"}]}
    assert client.post(f"{API}/transcripts", json=bad_segment).status_code == 422
    extra = {**base, "segments": [{"start": 0, "end": 1, "text": "x", "oops": 1}]}
    assert client.post(f"{API}/transcripts", json=extra).status_code == 422
    assert client.post(f"{API}/transcripts", json={**base, "full_text": ""}).status_code == 422
    assert client.post(f"{API}/transcripts", json={**base, "status": "nope"}).status_code == 422
    missing = {**base, "source_id": str(uuid.uuid4())}
    assert client.post(f"{API}/transcripts", json=missing).status_code == 404
    unknown_job = {**base, "job_id": str(uuid.uuid4())}
    assert client.post(f"{API}/transcripts", json=unknown_job).status_code == 404


# --- clips: CRUD y validación ------------------------------------------------------------
def test_clips_crud_and_filters(client):
    channel = make_channel(client)
    source = make_source(client)
    transcript = make_transcript(client, source["id"])
    clip = make_clip(
        client,
        source["id"],
        channel_id=channel["id"],
        transcript_id=transcript["id"],
        editorial_score=87.5,
        editorial_reason="Buen gancho",
    )
    assert clip["status"] == "candidate" and clip["aspect_ratio"] == "9:16"
    assert clip["editorial_score"] == 87.5

    by_channel = client.get(f"{API}/clips", params={"channel_id": channel["id"]}).json()
    assert [c["id"] for c in by_channel] == [clip["id"]]
    by_source = client.get(
        f"{API}/clips", params={"source_id": source["id"], "status": "candidate"}
    )
    assert [c["id"] for c in by_source.json()] == [clip["id"]]
    assert (
        client.get(f"{API}/clips", params={"source_id": source["id"], "status": "error"}).json()
        == []
    )
    assert client.get(f"{API}/clips/{clip['id']}").json()["title"] == clip["title"]
    assert client.get(f"{API}/clips/{uuid.uuid4()}").status_code == 404

    patched = client.patch(
        f"{API}/clips/{clip['id']}",
        json={"title": "Nuevo", "status": "review", "end_sec": 20, "notes": "ok"},
    ).json()
    assert (patched["title"], patched["status"], patched["end_sec"]) == ("Nuevo", "review", 20)
    cleared = client.patch(f"{API}/clips/{clip['id']}", json={"channel_id": None}).json()
    assert cleared["channel_id"] is None


def test_clip_range_and_field_validation(client):
    source = make_source(client)
    base = {"source_id": source["id"], "title": "t"}
    for start, end in ((5, 5), (5, 4)):
        body = {**base, "start_sec": start, "end_sec": end}
        assert client.post(f"{API}/clips", json=body).status_code == 422
    assert (
        client.post(f"{API}/clips", json={**base, "start_sec": -1, "end_sec": 3}).status_code == 422
    )
    ok = {**base, "start_sec": 0, "end_sec": 3}
    assert client.post(f"{API}/clips", json={**ok, "editorial_score": 101}).status_code == 422
    assert client.post(f"{API}/clips", json={**ok, "editorial_score": -1}).status_code == 422
    assert client.post(f"{API}/clips", json={**ok, "aspect_ratio": "wide"}).status_code == 422
    assert client.post(f"{API}/clips", json={**ok, "title": ""}).status_code == 422
    assert client.post(f"{API}/clips", json={**ok, "status": "approved"}).status_code == 201
    assert (
        client.get(f"{API}/clips", params={"status": "approved", "source_id": source["id"]}).json()
        == []
    )
    assert (
        client.post(f"{API}/clips", json={**ok, "source_id": str(uuid.uuid4())}).status_code == 404
    )

    clip = make_clip(client, source["id"], start_sec=10, end_sec=20)
    # solo end_sec: se valida contra el start_sec guardado
    assert client.patch(f"{API}/clips/{clip['id']}", json={"end_sec": 5}).status_code == 422
    assert client.patch(f"{API}/clips/{clip['id']}", json={"start_sec": 30}).status_code == 422
    assert (
        client.patch(f"{API}/clips/{clip['id']}", json={"start_sec": 8, "end_sec": 8}).status_code
        == 422
    )
    assert client.patch(f"{API}/clips/{clip['id']}", json={"slug": "x"}).status_code == 422
    assert client.get(f"{API}/clips/{clip['id']}").json()["end_sec"] == 20


def test_clip_transcript_must_match_source(client):
    source = make_source(client)
    other = make_source(client)
    foreign = make_transcript(client, other["id"])
    body = {"source_id": source["id"], "title": "t", "start_sec": 0, "end_sec": 2}
    response = client.post(f"{API}/clips", json={**body, "transcript_id": foreign["id"]})
    assert response.status_code == 422
    unknown = client.post(f"{API}/clips", json={**body, "transcript_id": str(uuid.uuid4())})
    assert unknown.status_code == 404


def test_clip_paths_block_traversal_and_are_stored_relative(client):
    source = make_source(client)
    for field in ("output_path", "subtitle_path"):
        for bad in ("../fuera.mp4", "completed/../../fuera.mp4", "C:\\Windows\\x.mp4", "a|b.mp4"):
            body = {
                "source_id": source["id"],
                "title": "t",
                "start_sec": 0,
                "end_sec": 3,
                field: bad,
            }
            assert client.post(f"{API}/clips", json=body).status_code == 422, (field, bad)

    clip = make_clip(
        client, source["id"], output_path="completed/clip.mp4", subtitle_path="completed\\clip.srt"
    )
    assert clip["output_path"] == "completed/clip.mp4"
    assert clip["subtitle_path"] == "completed/clip.srt"

    for field in ("output_path", "subtitle_path"):
        response = client.patch(f"{API}/clips/{clip['id']}", json={field: "../fuera.mp4"})
        assert response.status_code == 422, field
    unchanged = client.get(f"{API}/clips/{clip['id']}").json()
    assert unchanged["output_path"] == "completed/clip.mp4"
    cleared = client.patch(f"{API}/clips/{clip['id']}", json={"output_path": None}).json()
    assert cleared["output_path"] is None


def test_clip_db_constraints(db_session):
    from app.models import Source, SourceType

    source = Source(name="s", source_type=SourceType.DEMO, creator_name="c")
    db_session.add(source)
    db_session.flush()
    db_session.add(Clip(source_id=source.id, title="x", start_sec=5, end_sec=5))
    with pytest.raises(IntegrityError):
        db_session.flush()


# --- guardián de plataforma: unidad -----------------------------------------------------
def test_check_platform_allowed_unit():
    assert check_platform_allowed(SimpleNamespace(allowed_platforms=[]), "tiktok")[0]
    assert check_platform_allowed(SimpleNamespace(allowed_platforms=None), "tiktok")[0]
    rights = SimpleNamespace(allowed_platforms=["youtube_shorts"])
    assert check_platform_allowed(rights, "youtube_shorts")[0]
    allowed, reason = check_platform_allowed(rights, "tiktok")
    assert not allowed and "tiktok" in reason and "youtube_shorts" in reason


def test_validate_rights_for_channel_unit():
    from app.models import ChannelPlatform, VerificationStatus

    verified = SimpleNamespace(
        verification_status=VerificationStatus.VERIFIED,
        valid_from=None,
        valid_until=None,
        allowed_platforms=["tiktok"],
    )
    assert validate_rights_for_channel(verified, ChannelPlatform.TIKTOK)[0]
    assert not validate_rights_for_channel(verified, ChannelPlatform.YOUTUBE_SHORTS)[0]
    pending = SimpleNamespace(
        verification_status=VerificationStatus.PENDING,
        valid_from=None,
        valid_until=None,
        allowed_platforms=["tiktok"],
    )
    ok, reason = validate_rights_for_channel(pending, ChannelPlatform.TIKTOK)
    assert not ok and "pendiente" in reason
    assert not validate_rights_for_channel(None, ChannelPlatform.TIKTOK)[0]


# --- guardián de plataforma: jobs --------------------------------------------------------
def test_job_blocked_when_channel_platform_not_allowed(client):
    channel = make_channel(client, platform="tiktok")
    rights = make_rights(client, allowed_platforms=["youtube_shorts"])
    source = make_source(client, rights["id"])
    job = make_job(client, channel_id=channel["id"], source_id=source["id"])

    response = set_status(client, job["id"], "analyzing")
    assert response.status_code == 409
    assert "tiktok" in response.json()["detail"]
    assert client.post(f"{API}/jobs/{job['id']}/simulate").status_code == 409
    assert client.get(f"{API}/jobs/{job['id']}").json()["status"] == "received"
    events = [w["event"] for w in warning_logs(client, job["id"])]
    assert events == ["job.platform_blocked", "job.platform_blocked"]


def test_job_allowed_when_platform_listed_or_list_empty(client):
    channel = make_channel(client, platform="tiktok")
    for platforms in (["tiktok", "youtube_shorts"], []):
        rights = make_rights(client, allowed_platforms=platforms)
        source = make_source(client, rights["id"])
        job = make_job(client, channel_id=channel["id"], source_id=source["id"])
        assert set_status(client, job["id"], "analyzing").status_code == 200, platforms


def test_job_platform_check_also_guards_later_stages(client):
    channel = make_channel(client, platform="tiktok")
    rights = make_rights(client, allowed_platforms=["tiktok"])
    source = make_source(client, rights["id"])
    job = make_job(client, channel_id=channel["id"], source_id=source["id"])
    for target in ("analyzing", "candidate"):
        assert set_status(client, job["id"], target).status_code == 200
    client.patch(f"{API}/rights/{rights['id']}", json={"allowed_platforms": ["youtube_shorts"]})
    assert set_status(client, job["id"], "editing").status_code == 409


# --- guardián de derechos y plataforma: aprobación de clips -------------------------------
def test_clip_approval_with_valid_rights_and_platform(client):
    channel = make_channel(client, platform="tiktok")
    rights = make_rights(client, allowed_platforms=["tiktok"])
    source = make_source(client, rights["id"])
    clip = make_clip(client, source["id"], channel_id=channel["id"])
    response = approve(client, clip["id"])
    assert response.status_code == 200 and response.json()["status"] == "approved"
    logs = client.get(f"{API}/logs", params={"entity_id": clip["id"]}).json()
    assert "clip.status_changed" in {log["event"] for log in logs}


def test_clip_approval_blocked_by_platform_with_warning(client):
    channel = make_channel(client, platform="tiktok")
    rights = make_rights(client, allowed_platforms=["youtube_shorts"])
    source = make_source(client, rights["id"])
    clip = make_clip(client, source["id"], channel_id=channel["id"])
    response = approve(client, clip["id"])
    assert response.status_code == 409
    assert "tiktok" in response.json()["detail"]
    assert client.get(f"{API}/clips/{clip['id']}").json()["status"] == "candidate"
    warnings = warning_logs(client, clip["id"])
    assert [w["event"] for w in warnings] == ["clip.platform_blocked"]
    assert warnings[0]["metadata_json"]["to_status"] == "approved"


def test_clip_approval_blocked_without_valid_rights(client):
    clip_without = make_clip(client, make_source(client)["id"])
    assert approve(client, clip_without["id"]).status_code == 409
    assert [w["event"] for w in warning_logs(client, clip_without["id"])] == ["clip.rights_blocked"]

    expired = make_rights(
        client, verification_status="expired", valid_from=iso(-90), valid_until=iso(-1)
    )
    clip_expired = make_clip(client, make_source(client, expired["id"])["id"])
    assert approve(client, clip_expired["id"]).status_code == 409

    pending = make_rights(client, valid=False)
    clip_pending = make_clip(client, make_source(client, pending["id"])["id"])
    assert approve(client, clip_pending["id"]).status_code == 409


def test_clip_approval_without_channel_only_needs_valid_rights(client):
    rights = make_rights(client, allowed_platforms=["youtube_shorts"])
    clip = make_clip(client, make_source(client, rights["id"])["id"])
    assert approve(client, clip["id"]).status_code == 200


def test_clip_approval_checks_new_channel_in_same_patch_without_persisting_it(client):
    rights = make_rights(client, allowed_platforms=["youtube_shorts"])
    source = make_source(client, rights["id"])
    clip = make_clip(client, source["id"])
    bad_channel = make_channel(client, platform="tiktok")
    response = client.patch(
        f"{API}/clips/{clip['id']}", json={"status": "approved", "channel_id": bad_channel["id"]}
    )
    assert response.status_code == 409
    stored = client.get(f"{API}/clips/{clip['id']}").json()
    assert stored["status"] == "candidate" and stored["channel_id"] is None


def test_other_clip_status_changes_do_not_need_rights(client):
    clip = make_clip(client, make_source(client)["id"])
    for status in ("rendering", "review", "rejected", "error"):
        response = client.patch(f"{API}/clips/{clip['id']}", json={"status": status})
        assert response.status_code == 200, status
