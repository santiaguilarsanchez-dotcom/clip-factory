"""Idempotent demo seed data. Run with: python -m app.seed

Every record has is_demo=True and a [DEMO] prefix. Records are identified by natural key
(slug, evidence_ref, name or demo_ref), so running the command again duplicates nothing.
"""

from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.core.logging import configure_logging
from app.models import (
    Channel,
    ChannelPlatform,
    ChannelStatus,
    JobStatus,
    JobType,
    LogLevel,
    ProcessingJob,
    Rights,
    Source,
    SourceStatus,
    SourceType,
    VerificationStatus,
)
from app.services.audit import record_log
from app.services.common import utcnow

COMPONENT = "demo_seed"
ALL_PLATFORMS = [p.value for p in ChannelPlatform if p != ChannelPlatform.OTHER]


def _log_created(db: Session, entity_type: str, entity: Any, label: str) -> None:
    record_log(
        db,
        LogLevel.INFO,
        "demo.seeded",
        COMPONENT,
        f"[DEMO] {entity_type} created: {label}",
        entity_type,
        entity.id,
        {"is_demo": True},
    )


def _channels(db: Session, created: dict[str, int]) -> dict[str, Channel]:
    specs = [
        (
            "demo-gaming-gta-vi",
            "[DEMO] Gaming GTA VI",
            ChannelPlatform.YOUTUBE_SHORTS,
            "Gaming / GTA VI",
        ),
        ("demo-streamers", "[DEMO] Streamers", ChannelPlatform.TIKTOK, "Streamers"),
        ("demo-podcasts", "[DEMO] Podcasts", ChannelPlatform.INSTAGRAM_REELS, "Podcasts"),
    ]
    result: dict[str, Channel] = {}
    for slug, name, platform, topic in specs:
        channel = db.scalar(select(Channel).where(Channel.slug == slug))
        if channel is None:
            channel = Channel(
                slug=slug,
                name=name,
                platform=platform,
                topic=topic,
                language="en",
                status=ChannelStatus.ACTIVE,
                editorial_config={"tone": "demo", "max_clip_seconds": 60},
                notes="[DEMO] Demo channel",
                is_demo=True,
            )
            db.add(channel)
            db.flush()
            _log_created(db, "channel", channel, name)
            created["channels"] += 1
        result[slug] = channel
    return result


def _rights(db: Session, created: dict[str, int]) -> dict[str, Rights]:
    now = utcnow()
    specs = {
        "valid": dict(
            holder_name="[DEMO] Authorized Creator",
            evidence_ref="[DEMO] demo-contract-001",
            scope="[DEMO] Short clips on YouTube Shorts, TikTok and Instagram Reels",
            allowed_platforms=ALL_PLATFORMS,
            commercial_use_allowed=True,
            restrictions=None,
            valid_from=now - timedelta(days=30),
            valid_until=now + timedelta(days=365),
            verification_status=VerificationStatus.VERIFIED,
        ),
        "expired": dict(
            holder_name="[DEMO] Expired License",
            evidence_ref="[DEMO] demo-contract-002",
            scope="[DEMO] License that already expired (used to test the block)",
            allowed_platforms=["youtube_shorts"],
            commercial_use_allowed=False,
            restrictions="[DEMO] Non-commercial use only",
            valid_from=now - timedelta(days=400),
            valid_until=now - timedelta(days=10),
            verification_status=VerificationStatus.EXPIRED,
        ),
    }
    result: dict[str, Rights] = {}
    for key, values in specs.items():
        rights = db.scalar(select(Rights).where(Rights.evidence_ref == values["evidence_ref"]))
        if rights is None:
            rights = Rights(**values, is_demo=True)
            db.add(rights)
            db.flush()
            _log_created(db, "rights", rights, values["evidence_ref"])
            created["rights"] += 1
        result[key] = rights
    return result


def _sources(db: Session, rights: dict[str, Rights], created: dict[str, int]) -> dict[str, Source]:
    specs = {
        "valid": ("[DEMO] Interview with valid rights", rights["valid"]),
        "expired": ("[DEMO] Stream with expired rights", rights["expired"]),
        "none": ("[DEMO] Podcast with no rights assigned", None),
    }
    result: dict[str, Source] = {}
    for key, (name, source_rights) in specs.items():
        source = db.scalar(select(Source).where(Source.name == name))
        if source is None:
            source = Source(
                name=name,
                source_type=SourceType.DEMO,
                creator_name="[DEMO] Sample creator",
                description="[DEMO] Demo source without a real file",
                status=SourceStatus.REGISTERED,
                rights_id=source_rights.id if source_rights else None,
                is_demo=True,
            )
            db.add(source)
            db.flush()
            _log_created(db, "source", source, name)
            created["sources"] += 1
        result[key] = source
    return result


def _jobs(
    db: Session,
    channels: dict[str, Channel],
    sources: dict[str, Source],
    created: dict[str, int],
) -> None:
    now = utcnow()
    specs = [
        {
            "ref": "job-received",
            "status": JobStatus.RECEIVED,
            "progress": 0,
            "channel": "demo-gaming-gta-vi",
            "source": "valid",
        },
        {
            "ref": "job-review",
            "status": JobStatus.REVIEW,
            "progress": 100,
            "channel": "demo-streamers",
            "source": "valid",
            "started_at": now - timedelta(hours=2),
        },
        {
            "ref": "job-error",
            "status": JobStatus.ERROR,
            "progress": 35,
            "channel": "demo-podcasts",
            "source": "expired",
            "started_at": now - timedelta(hours=5),
            "completed_at": now - timedelta(hours=4),
            "error_message": (
                "[DEMO] Simulated error: the source has expired rights; "
                "analysis was stopped before processing the content."
            ),
        },
    ]
    for spec in specs:
        existing = db.scalar(
            select(ProcessingJob).where(
                ProcessingJob.input_payload["demo_ref"].astext == spec["ref"]
            )
        )
        if existing is not None:
            continue
        job = ProcessingJob(
            job_type=JobType.DEMO_PIPELINE,
            status=spec["status"],
            priority=5,
            channel_id=channels[spec["channel"]].id,
            source_id=sources[spec["source"]].id,
            input_payload={"demo_ref": spec["ref"], "note": "[DEMO] sample job"},
            progress=spec["progress"],
            error_message=spec.get("error_message"),
            started_at=spec.get("started_at"),
            completed_at=spec.get("completed_at"),
            is_demo=True,
        )
        db.add(job)
        db.flush()
        _log_created(db, "processing_job", job, f"{spec['ref']} ({spec['status'].value})")
        created["jobs"] += 1


def seed_demo(db: Session) -> dict[str, int]:
    """Create any missing demo data. Returns how many records of each type were created."""
    created = {"channels": 0, "rights": 0, "sources": 0, "jobs": 0}
    channels = _channels(db, created)
    rights = _rights(db, created)
    sources = _sources(db, rights, created)
    _jobs(db, channels, sources, created)
    if any(created.values()):
        record_log(
            db,
            LogLevel.INFO,
            "demo.seed_completed",
            COMPONENT,
            "[DEMO] Demo seed completed",
            metadata={"created": created},
        )
    db.commit()
    return created


def main() -> None:
    configure_logging()
    with SessionLocal() as db:
        created = seed_demo(db)
    total = sum(created.values())
    print(
        f"Demo seed: {total} records created {created}"
        if total
        else "Demo seed: no changes (already present)"
    )


if __name__ == "__main__":
    main()
