import json
import logging
from pathlib import Path

import psycopg
import pytest

from phcol.core.errors import PipelineError
from phcol.db.migrate import migrate
from phcol.pipeline.ingest import replay
from tests.support.fake_pxweb import FakePxWeb
from tests.support.pipeline import SCOPE_2026, run_ingest, scalar


def test_replay_rebuilds_empty_raw_without_http(migrated_db: str, tmp_path: Path) -> None:
    fake = FakePxWeb()
    original = run_ingest(fake, migrated_db, tmp_path)
    request_count = len(fake.requests)
    with psycopg.connect(migrated_db, autocommit=True) as conn:
        conn.execute("DROP SCHEMA raw CASCADE")
    migrate(migrated_db)

    rebuilt = replay(original.landing_folder, database_url=migrated_db)

    assert len(fake.requests) == request_count
    assert scalar(migrated_db, "SELECT count(*) FROM raw.psa_cpi_observation_version") == SCOPE_2026
    assert scalar(migrated_db, "SELECT mode FROM raw.ingestion_run") == "replay"
    assert (
        scalar(
            migrated_db,
            "SELECT replay_of_run_id FROM raw.ingestion_run WHERE run_id = %s",
            (rebuilt.run_id,),
        )
        == original.run_id
    )


def test_replay_of_tampered_landing_fails_without_partial_load(
    migrated_db: str, tmp_path: Path
) -> None:
    original = run_ingest(FakePxWeb(), migrated_db, tmp_path)
    data_file = next(original.landing_folder.glob("part-*.json"))
    data_file.write_bytes(data_file.read_bytes() + b"tampered")

    try:
        replay(original.landing_folder, database_url=migrated_db)
    except Exception as error:
        assert "checksum mismatch" in str(error)
    else:
        raise AssertionError("tampered landing unexpectedly replayed")

    assert (
        scalar(
            migrated_db,
            "SELECT error_class FROM raw.ingestion_run WHERE mode = 'replay'",
        )
        == "landing_integrity_error"
    )
    assert (
        scalar(
            migrated_db,
            "SELECT count(*) FROM raw.source_payload p JOIN raw.ingestion_run r USING (run_id)"
            " WHERE r.mode = 'replay'",
        )
        == 0
    )


def test_replay_without_manifest_is_recorded_as_landing_failure(
    migrated_db: str, tmp_path: Path
) -> None:
    original = run_ingest(FakePxWeb(), migrated_db, tmp_path)
    (original.landing_folder / "manifest.json").unlink()

    with pytest.raises(PipelineError, match=r"manifest\.json"):
        replay(original.landing_folder, database_url=migrated_db)

    assert (
        scalar(
            migrated_db,
            "SELECT error_class FROM raw.ingestion_run WHERE mode = 'replay'",
        )
        == "landing_incomplete"
    )
    assert (
        scalar(
            migrated_db,
            "SELECT count(*) FROM raw.source_payload p JOIN raw.ingestion_run r USING (run_id)"
            " WHERE r.mode = 'replay'",
        )
        == 0
    )


def test_replay_rejects_manifest_missing_a_data_part(migrated_db: str, tmp_path: Path) -> None:
    original = run_ingest(FakePxWeb(), migrated_db, tmp_path)
    path = original.landing_folder / "manifest.json"
    manifest = json.loads(path.read_bytes())
    manifest["files"] = [
        entry
        for entry in manifest["files"]
        if entry["name"] not in {"part-0004.json", "part-0004.request.json"}
    ]
    path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(PipelineError, match="complete requested year range"):
        replay(original.landing_folder, database_url=migrated_db)

    assert (
        scalar(
            migrated_db,
            "SELECT error_class FROM raw.ingestion_run WHERE mode = 'replay'",
        )
        == "landing_failed"
    )
    assert (
        scalar(
            migrated_db,
            "SELECT count(*) FROM raw.source_payload p JOIN raw.ingestion_run r USING (run_id)"
            " WHERE r.mode = 'replay'",
        )
        == 0
    )


def test_replay_refuses_to_rewind_newer_observations(migrated_db: str, tmp_path: Path) -> None:
    fake = FakePxWeb()
    older = run_ingest(fake, migrated_db, tmp_path)
    key = ("PHILIPPINES", "0", 2026, "Jan")
    fake.values[key] = "999.0000000000000"
    run_ingest(fake, migrated_db, tmp_path)

    with pytest.raises(PipelineError, match="rewind"):
        replay(older.landing_folder, database_url=migrated_db)

    current = (
        "SELECT raw_value FROM raw.psa_cpi_observation_version WHERE superseded_by_run_id IS NULL"
        " AND geography_name = %s AND commodity_code = %s AND ref_year = %s AND ref_period = %s"
    )
    assert scalar(migrated_db, current, key) == "999.0000000000000"
    assert (
        scalar(migrated_db, "SELECT error_class FROM raw.ingestion_run WHERE mode = 'replay'")
        == "invalid_request"
    )


def _storage_events(caplog: pytest.LogCaptureFixture, event: str) -> list[dict[str, object]]:
    return [
        r.__dict__
        for r in caplog.records
        if r.getMessage() == event and r.__dict__.get("stage") == "read"
    ]


def test_replay_logs_one_storage_read(
    migrated_db: str, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    original = run_ingest(FakePxWeb(), migrated_db, tmp_path)
    caplog.clear()
    caplog.set_level(logging.INFO)

    rebuilt = replay(original.landing_folder, database_url=migrated_db)

    (event,) = _storage_events(caplog, "raw_storage_completed")
    files = [p for p in original.landing_folder.iterdir()]
    assert event["run_id"] == str(rebuilt.run_id)
    assert event["backend"] == "filesystem"
    assert event["object_count"] == len(files)  # Includes manifest.json.
    payloads = [p for p in files if p.name != "manifest.json"]
    assert event["payload_bytes_read"] == sum(p.stat().st_size for p in payloads)
    assert isinstance(event["duration_s"], float)


def test_replay_of_tampered_landing_logs_failed_storage_read(
    migrated_db: str, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    original = run_ingest(FakePxWeb(), migrated_db, tmp_path)
    data_file = next(original.landing_folder.glob("part-*.json"))
    data_file.write_bytes(data_file.read_bytes() + b"tampered")
    caplog.set_level(logging.INFO)

    with pytest.raises(PipelineError):
        replay(original.landing_folder, database_url=migrated_db)

    (event,) = _storage_events(caplog, "raw_storage_failed")
    assert event["error_class"] == "landing_integrity_error"
    assert event["backend"] == "filesystem"
