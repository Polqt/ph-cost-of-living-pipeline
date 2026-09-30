import json
import logging
from pathlib import Path

import pytest

from phcol.core.errors import StorageUnavailable
from phcol.pipeline.storage import FilesystemRawStorage
from tests.support.fake_pxweb import FakePxWeb
from tests.support.pipeline import SCOPE_2026, run_ingest, scalar


def test_full_scope_ingest_lands_payloads_and_records_versions(
    migrated_db: str, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    result = run_ingest(FakePxWeb(), migrated_db, tmp_path)

    assert result.status == "succeeded"
    manifest = json.loads((result.landing_folder / "manifest.json").read_bytes())
    landed = {f["name"] for f in manifest["files"]}
    assert landed == {p.name for p in result.landing_folder.iterdir()} - {"manifest.json"}
    assert scalar(migrated_db, "SELECT count(*) FROM raw.source_payload") == len(landed)
    assert scalar(migrated_db, "SELECT count(*) FROM raw.psa_cpi_observation_version") == SCOPE_2026
    assert (
        scalar(
            migrated_db,
            "SELECT count(*) FROM raw.psa_cpi_observation_version"
            " WHERE superseded_by_run_id IS NULL",
        )
        == SCOPE_2026
    )
    run_row = f"SELECT %s FROM raw.ingestion_run WHERE run_id = '{result.run_id}'"
    assert scalar(migrated_db, run_row % "status") == "succeeded"
    assert scalar(migrated_db, run_row % "cells_received") == SCOPE_2026
    assert scalar(migrated_db, run_row % "versions_inserted") == SCOPE_2026
    assert scalar(migrated_db, run_row % "source_table_updated") == "2026-09-04T09:26:28"

    storage_event = next(
        record for record in caplog.records if record.getMessage() == "raw_storage_completed"
    )
    assert storage_event.__dict__["run_id"] == str(result.run_id)
    assert storage_event.__dict__["dataset"] == "psa_cpi_2018_newgeo"
    assert storage_event.__dict__["backend"] == "filesystem"
    assert storage_event.__dict__["stage"] == "landing"
    assert storage_event.__dict__["duration_s"] >= 0
    assert storage_event.__dict__["object_count"] == len(landed) + 1  # Includes manifest.json.
    assert storage_event.__dict__["bytes_written"] > 0


def test_filesystem_landing_failure_logs_safe_storage_context(
    migrated_db: str, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    class FailingFilesystemStorage(FilesystemRawStorage):
        def put(self, run_uri: str, name: str, data: bytes) -> None:
            if name == "part-0001.request.json":
                raise StorageUnavailable("temporary storage failure")
            super().put(run_uri, name, data)

    caplog.set_level(logging.INFO)
    with pytest.raises(StorageUnavailable):
        run_ingest(FakePxWeb(), migrated_db, tmp_path, storage=FailingFilesystemStorage(tmp_path))

    storage_event = next(
        record for record in caplog.records if record.getMessage() == "raw_storage_failed"
    )
    assert storage_event.__dict__["dataset"] == "psa_cpi_2018_newgeo"
    assert storage_event.__dict__["backend"] == "filesystem"
    assert storage_event.__dict__["stage"] == "landing"
    assert storage_event.__dict__["error_class"] == "storage_unavailable"
    assert storage_event.__dict__["duration_s"] >= 0
    assert storage_event.__dict__["object_count"] == 2
    assert storage_event.__dict__["bytes_written"] > 0
    assert "temporary storage failure" not in repr(storage_event.__dict__)
    assert "payload" not in storage_event.__dict__


def test_rerun_with_unchanged_source_creates_no_new_versions(
    migrated_db: str, tmp_path: Path
) -> None:
    fake = FakePxWeb()
    run_ingest(fake, migrated_db, tmp_path)

    second = run_ingest(fake, migrated_db, tmp_path)

    assert scalar(migrated_db, "SELECT count(*) FROM raw.psa_cpi_observation_version") == SCOPE_2026
    assert (
        scalar(
            migrated_db,
            "SELECT count(*) FROM raw.psa_cpi_observation_version "
            f"WHERE last_seen_run_id = '{second.run_id}'",
        )
        == SCOPE_2026
    )
    run_row = f"SELECT %s FROM raw.ingestion_run WHERE run_id = '{second.run_id}'"
    assert scalar(migrated_db, run_row % "versions_inserted") == 0
    assert scalar(migrated_db, run_row % "observations_unchanged") == SCOPE_2026
    assert (
        scalar(migrated_db, "SELECT count(*) FROM raw.ingestion_run WHERE status = 'succeeded'")
        == 2
    )


def test_overlapping_month_ranges_expand_to_same_years_without_duplicates(
    migrated_db: str, tmp_path: Path
) -> None:
    fake = FakePxWeb()
    run_ingest(fake, migrated_db, tmp_path, start="2026-01", end="2026-03")
    second = run_ingest(fake, migrated_db, tmp_path, start="2026-02", end="2027-01")

    assert scalar(migrated_db, "SELECT count(*) FROM raw.psa_cpi_observation_version") == SCOPE_2026
    assert scalar(
        migrated_db,
        "SELECT resolved_years FROM raw.ingestion_run WHERE run_id = %s",
        (second.run_id,),
    ) == [2026]
    assert (
        scalar(
            migrated_db,
            "SELECT observations_unchanged FROM raw.ingestion_run WHERE run_id = %s",
            (second.run_id,),
        )
        == SCOPE_2026
    )
