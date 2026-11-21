"""Datos semilla demo, idempotentes. Ejecutar con: python -m app.seed

Todo registro lleva is_demo=True y prefijo [DEMO]. Se identifica por clave natural
(slug, evidence_ref, nombre o demo_ref), por lo que repetir el comando no duplica nada.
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
        f"[DEMO] {entity_type} creado: {label}",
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
                language="es",
                status=ChannelStatus.ACTIVE,
                editorial_config={"tone": "demo", "max_clip_seconds": 60},
                notes="[DEMO] Canal de demostración",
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
            holder_name="[DEMO] Creador Autorizado",
            evidence_ref="[DEMO] contrato-demo-001",
            scope="[DEMO] Clips cortos en YouTube Shorts, TikTok e Instagram Reels",
            allowed_platforms=ALL_PLATFORMS,
            commercial_use_allowed=True,
            restrictions=None,
            valid_from=now - timedelta(days=30),
            valid_until=now + timedelta(days=365),
            verification_status=VerificationStatus.VERIFIED,
        ),
        "expired": dict(
            holder_name="[DEMO] Licencia Vencida",
            evidence_ref="[DEMO] contrato-demo-002",
            scope="[DEMO] Licencia que ya venció (sirve para probar el bloqueo)",
            allowed_platforms=["youtube_shorts"],
            commercial_use_allowed=False,
            restrictions="[DEMO] Solo uso no comercial",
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
        "valid": ("[DEMO] Entrevista con permiso vigente", rights["valid"]),
        "expired": ("[DEMO] Stream con permiso vencido", rights["expired"]),
        "none": ("[DEMO] Podcast sin permiso asignado", None),
    }
    result: dict[str, Source] = {}
    for key, (name, source_rights) in specs.items():
        source = db.scalar(select(Source).where(Source.name == name))
        if source is None:
            source = Source(
                name=name,
                source_type=SourceType.DEMO,
                creator_name="[DEMO] Creador de ejemplo",
                description="[DEMO] Fuente de demostración sin archivo real",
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
                "[DEMO] Error simulado: la fuente tiene un permiso vencido; "
                "se detuvo el análisis antes de procesar el contenido."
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
            input_payload={"demo_ref": spec["ref"], "note": "[DEMO] trabajo de ejemplo"},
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
    """Crea los datos demo que falten. Devuelve cuántos registros creó de cada tipo."""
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
            "[DEMO] Seed demo ejecutado",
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
        f"Seed demo: {total} registros creados {created}"
        if total
        else "Seed demo: sin cambios (ya existía)"
    )


if __name__ == "__main__":
    main()
