"""Pruebas unitarias: storage, rights_service, auditoría y máquina de estados."""

import hashlib
from datetime import timedelta
from types import SimpleNamespace

import pytest

from app.models import JobStatus, VerificationStatus
from app.services import storage
from app.services.audit import record_log, sanitize_metadata
from app.services.common import utcnow
from app.services.errors import BusinessValidationError
from app.services.job_service import ALLOWED_TRANSITIONS, RIGHTS_GUARDED_STATUSES
from app.services.rights_service import is_rights_valid


# --- storage -----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "bad",
    ["../outside.txt", "..\\..\\outside.txt", "incoming/../../outside.txt", "", "   ", "a\x00b"],
)
def test_storage_blocks_traversal_and_invalid_names(tmp_path, bad):
    with pytest.raises(BusinessValidationError):
        storage.resolve_in_storage(bad, root=tmp_path)


def test_storage_blocks_absolute_path_outside_root(tmp_path):
    outside = tmp_path.parent / "other.txt"
    with pytest.raises(BusinessValidationError):
        storage.resolve_in_storage(str(outside), root=tmp_path)


def test_storage_blocks_root_itself_and_special_chars(tmp_path):
    for bad in (".", "incoming/a|b.txt", "incoming/file.txt:stream"):
        with pytest.raises(BusinessValidationError):
            storage.resolve_in_storage(bad, root=tmp_path)


def test_storage_accepts_inside_path_and_hashes(tmp_path):
    (tmp_path / "incoming").mkdir()
    target = tmp_path / "incoming" / "clip.bin"
    target.write_bytes(b"hello clip factory")
    resolved = storage.resolve_in_storage("incoming/clip.bin", root=tmp_path)
    assert resolved == target.resolve()
    assert storage.to_relative(resolved, root=tmp_path) == "incoming/clip.bin"
    sha, size = storage.file_info(resolved)
    assert sha == hashlib.sha256(b"hello clip factory").hexdigest()
    assert size == len(b"hello clip factory")


def test_storage_file_info_missing_returns_none(tmp_path):
    assert storage.file_info(tmp_path / "nope.bin") is None


def test_storage_summary_counts_files_ignoring_gitkeep(tmp_path):
    for name in ("incoming", "processing", "completed", "archive"):
        (tmp_path / name).mkdir()
        (tmp_path / name / ".gitkeep").touch()
    (tmp_path / "incoming" / "a.bin").write_bytes(b"12345")
    (tmp_path / "archive" / "b.bin").write_bytes(b"123")
    summary = storage.storage_summary(root=tmp_path)
    assert summary["folders"]["incoming"] == {"exists": True, "files": 1, "bytes": 5}
    assert summary["folders"]["archive"]["files"] == 1
    assert summary["folders"]["processing"]["files"] == 0
    assert summary["total_files"] == 2
    assert summary["total_bytes"] == 8


# --- rights ------------------------------------------------------------------------------
def _rights(status, valid_from=None, valid_until=None):
    return SimpleNamespace(
        verification_status=status, valid_from=valid_from, valid_until=valid_until
    )


def test_rights_valid():
    now = utcnow()
    ok, _ = is_rights_valid(
        _rights(VerificationStatus.VERIFIED, now - timedelta(days=1), now + timedelta(days=1))
    )
    assert ok


def test_rights_without_dates_but_verified_is_valid():
    assert is_rights_valid(_rights(VerificationStatus.VERIFIED))[0]


def test_rights_absent():
    ok, reason = is_rights_valid(None)
    assert not ok and "Sin permiso" in reason


@pytest.mark.parametrize(
    "status",
    [
        VerificationStatus.PENDING,
        VerificationStatus.EXPIRED,
        VerificationStatus.REVOKED,
        VerificationStatus.AMBIGUOUS,
    ],
)
def test_rights_non_verified_statuses_are_invalid(status):
    assert not is_rights_valid(_rights(status))[0]


def test_rights_expired_by_date_and_not_yet_valid():
    now = utcnow()
    ok, reason = is_rights_valid(
        _rights(VerificationStatus.VERIFIED, valid_until=now - timedelta(seconds=1))
    )
    assert not ok and "vencido" in reason
    ok, reason = is_rights_valid(
        _rights(VerificationStatus.VERIFIED, valid_from=now + timedelta(days=1))
    )
    assert not ok and "vigente" in reason


# --- auditoría ---------------------------------------------------------------------------
def test_sanitize_metadata_redacts_sensitive_keys_recursively():
    clean = sanitize_metadata(
        {
            "ok": 1,
            "password": "x",
            "nested": {"API_TOKEN": "y", "fine": [{"secret_value": "z", "a": 2}]},
            "api_key": "k",
        }
    )
    assert clean["ok"] == 1
    assert clean["password"] == "[REDACTED]"
    assert clean["nested"]["API_TOKEN"] == "[REDACTED]"
    assert clean["nested"]["fine"][0] == {"secret_value": "[REDACTED]", "a": 2}
    assert clean["api_key"] == "[REDACTED]"


def test_record_log_persists_sanitized_metadata(db_session):
    log = record_log(
        db_session, "info", "test.event", "tests", "msg", metadata={"token": "abc", "n": 1}
    )
    assert log.metadata_json == {"token": "[REDACTED]", "n": 1}


# --- máquina de estados ------------------------------------------------------------------
def test_state_machine_is_complete_and_explicit():
    assert set(ALLOWED_TRANSITIONS) == set(JobStatus)
    for current, targets in ALLOWED_TRANSITIONS.items():
        assert current not in targets
    assert ALLOWED_TRANSITIONS[JobStatus.PUBLISHED] == frozenset()
    assert ALLOWED_TRANSITIONS[JobStatus.REJECTED] == frozenset()
    assert RIGHTS_GUARDED_STATUSES == {
        JobStatus.ANALYZING,
        JobStatus.EDITING,
        JobStatus.APPROVED,
        JobStatus.SCHEDULED,
    }
