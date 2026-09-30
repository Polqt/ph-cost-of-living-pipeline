from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest

_RUNBOOK = Path(__file__).resolve().parents[2] / "docs" / "runbooks" / "operations.md"
_EXPECTED_QUERIES = {
    "run_health",
    "recent_runs",
    "quarantine_summary",
    "quarantine_cells",
    "storage_evidence",
    "observation_revisions",
}


def _documented_queries() -> dict[str, str]:
    text = _RUNBOOK.read_text(encoding="utf-8")
    return {
        name: sql.strip()
        for name, sql in re.findall(r"```sql\s*-- operation: ([a-z_]+)\s*(.*?)```", text, re.DOTALL)
    }


def test_runbook_queries_are_read_only_and_execute_on_postgresql(migrated_db: str) -> None:
    queries = _documented_queries()
    assert set(queries) == _EXPECTED_QUERIES

    with psycopg.connect(migrated_db) as conn, conn.transaction():
        conn.execute("SET TRANSACTION READ ONLY")
        for sql in queries.values():
            assert sql.lstrip().lower().startswith(("select", "with", "("))
            conn.execute(sql)


@pytest.mark.integration
def test_runbook_queries_distinguish_run_health_and_show_quality_evidence(
    migrated_db: str,
) -> None:
    now = datetime.now(UTC)
    original_run, revision_run, failed_run, stale_run, replay_run = (uuid4() for _ in range(5))
    source_table_id = "0012M4ACP22"
    business_key = (source_table_id, "PHILIPPINES", "01", 2026, "Jan")

    with psycopg.connect(migrated_db) as conn:
        conn.execute(
            "INSERT INTO raw.ingestion_run"
            " (run_id, dataset, mode, status, started_at, finished_at, landing_uri)"
            " VALUES (%s, 'psa_cpi_2018_newgeo', 'ingest', 'succeeded', %s, %s, %s)",
            (original_run, now - timedelta(days=5), now - timedelta(days=5), "s3://raw/old"),
        )
        conn.execute(
            "INSERT INTO raw.ingestion_run"
            " (run_id, dataset, mode, status, started_at, finished_at, landing_uri,"
            " requests_made, cells_received, versions_inserted, observations_unchanged,"
            " cells_quarantined)"
            " VALUES (%s, 'psa_cpi_2018_newgeo', 'ingest', 'succeeded', %s, %s, %s,"
            " 6, 3640, 1, 3638, 1)",
            (revision_run, now - timedelta(days=2), now - timedelta(days=2), "s3://raw/new"),
        )
        conn.execute(
            "INSERT INTO raw.ingestion_run"
            " (run_id, dataset, mode, status, replay_of_run_id, started_at, finished_at)"
            " VALUES (%s, 'psa_cpi_2018_newgeo', 'replay', 'succeeded', %s, %s, %s)",
            (replay_run, revision_run, now - timedelta(hours=1), now - timedelta(hours=1)),
        )
        conn.execute(
            "INSERT INTO raw.ingestion_run"
            " (run_id, dataset, mode, status, started_at, finished_at, error_class, error_message)"
            " VALUES (%s, 'psa_cpi_2018_newgeo', 'ingest', 'failed', %s, %s,"
            " 'source_rejected', 'fixture failure')",
            (failed_run, now - timedelta(days=1), now - timedelta(days=1)),
        )
        conn.execute(
            "INSERT INTO raw.ingestion_run"
            " (run_id, dataset, mode, status, started_at)"
            " VALUES (%s, 'psa_cpi_2018_newgeo', 'ingest', 'running', %s)",
            (stale_run, now - timedelta(hours=3)),
        )
        for _run_id, value, superseded_by in (
            (original_run, 100.0, revision_run),
            (revision_run, 101.0, None),
        ):
            conn.execute(
                "INSERT INTO raw.psa_cpi_observation_version"
                " (source_table_id, geography_name, commodity_code, ref_year, ref_period,"
                " value, value_status, raw_value, geography_label_raw, commodity_label_raw,"
                " commodity_name, first_seen_run_id, last_seen_run_id, superseded_by_run_id)"
                " VALUES (%s, %s, %s, %s, %s, %s, 'available', %s, 'Philippines',"
                " 'All items', 'All items', %s, %s, %s)",
                (
                    *business_key,
                    value,
                    str(value),
                    original_run if superseded_by else revision_run,
                    original_run if superseded_by else revision_run,
                    superseded_by,
                ),
            )
        conn.execute(
            "INSERT INTO raw.source_payload (run_id, file_name, kind, uri, sha256, size_bytes)"
            " VALUES (%s, 'part-0001.json', 'data', 's3://raw/new/part-0001.json', %s, 42)",
            (revision_run, "a" * 64),
        )
        conn.execute(
            "INSERT INTO raw.quarantine"
            " (run_id, file_name, rule, reason, source_table_id, geography_name,"
            " commodity_code, ref_year, ref_period, raw_record)"
            " VALUES (%s, 'part-0001.json', 'invalid_value', 'not numeric', %s, %s, %s,"
            " 2026, 'Jan', '{\"values\":[\"bad\"]}'::jsonb)",
            (revision_run, source_table_id, "PHILIPPINES", "01"),
        )

        queries = _documented_queries()
        health = {row[0]: row for row in conn.execute(queries["run_health"]).fetchall()}
        assert set(health) == {"latest_success", "latest_failure", "stale_running"}
        assert health["latest_success"][1] == revision_run
        assert health["latest_failure"][1] == failed_run
        assert health["latest_failure"][3] == "failed"
        assert health["stale_running"][1] == stale_run
        assert health["stale_running"][3] == "running"

        quarantine_summary = conn.execute(queries["quarantine_summary"]).fetchall()
        assert quarantine_summary == [(revision_run, "invalid_value", "not numeric", 1)]
        quarantine_cells = conn.execute(queries["quarantine_cells"]).fetchall()
        assert quarantine_cells[0][0:6] == (
            revision_run,
            "invalid_value",
            source_table_id,
            "PHILIPPINES",
            "01",
            2026,
        )

        storage_rows = conn.execute(queries["storage_evidence"]).fetchall()
        assert any(
            row[0] == revision_run and row[6] == "s3://raw/new/part-0001.json"
            for row in storage_rows
        )

        revision_rows = conn.execute(queries["observation_revisions"]).fetchall()
        assert [(row[5], row[7]) for row in revision_rows] == [
            (100, original_run),
            (101, revision_run),
        ]
        assert revision_rows[0][9] == revision_run
        assert revision_rows[1][9] is None
