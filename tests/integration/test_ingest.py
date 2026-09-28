import json
from pathlib import Path

import psycopg

from phcol.db.migrate import migrate
from phcol.pipeline.ingest import RunResult, ingest
from phcol.psa import client, cpi
from tests.support.fake_pxweb import FakePxWeb

FULL_SCOPE = 20 * 14 * 1 * 13  # geographies x commodities x year 2026 (scope floor) x periods


def run(fake: FakePxWeb, db_url: str, landing: Path) -> RunResult:
    with client.new_http_client(transport=fake.transport()) as http:
        return ingest(
            cpi.DATASET,
            start=None,
            end=None,
            database_url=db_url,
            landing_root=landing,
            http=http,
            sleep=lambda _s: None,
        )


def scalar(db_url: str, sql: str) -> object:
    with psycopg.connect(db_url) as conn:
        row = conn.execute(sql).fetchone()
    assert row is not None
    return row[0]


def test_full_scope_ingest_lands_payloads_and_records_versions(
    test_db_url: str, tmp_path: Path
) -> None:
    migrate(test_db_url)

    result = run(FakePxWeb(), test_db_url, tmp_path)

    assert result.status == "succeeded"
    manifest = json.loads((result.landing_folder / "manifest.json").read_bytes())
    landed = {f["name"] for f in manifest["files"]}
    assert landed == {p.name for p in result.landing_folder.iterdir()} - {"manifest.json"}
    assert scalar(test_db_url, "SELECT count(*) FROM raw.source_payload") == len(landed)
    assert scalar(test_db_url, "SELECT count(*) FROM raw.psa_cpi_observation_version") == FULL_SCOPE
    assert (
        scalar(
            test_db_url,
            "SELECT count(*) FROM raw.psa_cpi_observation_version"
            " WHERE superseded_by_run_id IS NULL",
        )
        == FULL_SCOPE
    )
    run_row = f"SELECT %s FROM raw.ingestion_run WHERE run_id = '{result.run_id}'"
    assert scalar(test_db_url, run_row % "status") == "succeeded"
    assert scalar(test_db_url, run_row % "cells_received") == FULL_SCOPE
    assert scalar(test_db_url, run_row % "versions_inserted") == FULL_SCOPE
    assert scalar(test_db_url, run_row % "source_table_updated") == "2026-09-04T09:26:28"


def test_rerun_with_unchanged_source_creates_no_new_versions(
    test_db_url: str, tmp_path: Path
) -> None:
    migrate(test_db_url)
    fake = FakePxWeb()
    run(fake, test_db_url, tmp_path)

    second = run(fake, test_db_url, tmp_path)

    assert scalar(test_db_url, "SELECT count(*) FROM raw.psa_cpi_observation_version") == FULL_SCOPE
    assert (
        scalar(
            test_db_url,
            "SELECT count(*) FROM raw.psa_cpi_observation_version "
            f"WHERE last_seen_run_id = '{second.run_id}'",
        )
        == FULL_SCOPE
    )
    run_row = f"SELECT %s FROM raw.ingestion_run WHERE run_id = '{second.run_id}'"
    assert scalar(test_db_url, run_row % "versions_inserted") == 0
    assert scalar(test_db_url, run_row % "observations_unchanged") == FULL_SCOPE
    assert (
        scalar(test_db_url, "SELECT count(*) FROM raw.ingestion_run WHERE status = 'succeeded'")
        == 2
    )
