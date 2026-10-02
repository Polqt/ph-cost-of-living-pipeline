from __future__ import annotations

import os
import shutil
import subprocess
from datetime import date
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DBT_PROJECT = PROJECT_ROOT / "dbt"


def _dbt_environment(database_url: str, target_schema: str) -> dict[str, str]:
    settings = conninfo_to_dict(database_url)
    env = os.environ.copy()
    env.update(
        {
            "DBT_HOST": str(settings.get("host") or "127.0.0.1"),
            "POSTGRES_PORT": str(settings.get("port") or 5432),
            "POSTGRES_USER": str(settings["user"]),
            "POSTGRES_PASSWORD": str(settings.get("password") or ""),
            "POSTGRES_DB": str(settings["dbname"]),
            "DBT_SCHEMA": target_schema,
        }
    )
    return env


@pytest.mark.integration
def test_dbt_doe_staging_selects_current_rows_and_preserves_source_fields(
    migrated_db: str,
) -> None:
    first_run_id, revision_run_id, last_seen_run_id = uuid4(), uuid4(), uuid4()
    target_schema = f"m4c_doe_test_{uuid4().hex[:12]}"

    with psycopg.connect(migrated_db) as conn:
        for run_id in (first_run_id, revision_run_id, last_seen_run_id):
            conn.execute(
                "INSERT INTO raw.ingestion_run (run_id, dataset, mode, status, finished_at)"
                " VALUES (%s, 'doe_ncr_retail_pump_prices', 'ingest', 'succeeded', now())",
                (run_id,),
            )
        conn.execute(
            "INSERT INTO raw.doe_ncr_observation_version"
            " (report_period_start, report_period_end, area_label_raw, product_label_raw,"
            " measure_label_raw, value, unit, value_status, raw_value_token,"
            " first_seen_run_id, last_seen_run_id, superseded_by_run_id)"
            " VALUES ('2026-07-28', '2026-08-03', 'Taguig Cty', 'DIESEL PLUS',"
            " 'COMMON PRICE', 70.00, 'PHP/liter', 'available', '70.00', %s, %s, %s)",
            (first_run_id, first_run_id, revision_run_id),
        )
        conn.execute(
            "INSERT INTO raw.doe_ncr_observation_version"
            " (report_period_start, report_period_end, area_label_raw, product_label_raw,"
            " measure_label_raw, value, unit, value_status, raw_value_token,"
            " first_seen_run_id, last_seen_run_id)"
            " VALUES ('2026-07-28', '2026-08-03', 'Taguig Cty', 'DIESEL PLUS',"
            " 'COMMON PRICE', 72.50, 'PHP/liter', 'available', '72.50', %s, %s)",
            (revision_run_id, last_seen_run_id),
        )
        conn.execute(
            "INSERT INTO raw.doe_ncr_observation_version"
            " (report_period_start, report_period_end, area_label_raw, product_label_raw,"
            " measure_label_raw, value, unit, value_status, raw_value_token,"
            " first_seen_run_id, last_seen_run_id)"
            " VALUES ('2026-07-28', '2026-08-03', 'Navotas City', 'RON 100',"
            " 'COMMON PRICE', NULL, 'PHP/liter', 'not_available', '#N/A', %s, %s)",
            (revision_run_id, revision_run_id),
        )

    try:
        executable = shutil.which("dbt")
        assert executable is not None, "dbt must be installed in the development dependency groups"
        result = subprocess.run(
            [
                executable,
                "build",
                "--project-dir",
                str(DBT_PROJECT),
                "--profiles-dir",
                str(DBT_PROJECT),
                "--target",
                "ci",
                "--select",
                "stg_doe_ncr__observations",
            ],
            check=False,
            capture_output=True,
            text=True,
            env=_dbt_environment(migrated_db, target_schema),
        )
        assert result.returncode == 0, result.stdout + result.stderr

        with psycopg.connect(migrated_db) as conn:
            observations = conn.execute(
                f"SELECT report_period_start, report_period_end, area_label_raw,"
                f" product_label_raw, measure_label_raw, common_price, unit,"
                f" value_status, raw_value_token, version_id, first_seen_run_id,"
                f' last_seen_run_id FROM "{target_schema}_staging".stg_doe_ncr__observations'
                " ORDER BY area_label_raw"
            ).fetchall()
            relation_type = conn.execute(
                "SELECT table_type FROM information_schema.tables"
                " WHERE table_schema = %s AND table_name = 'stg_doe_ncr__observations'",
                (f"{target_schema}_staging",),
            ).fetchone()

        assert relation_type == ("VIEW",)
        assert len(observations) == 2  # The superseded version is not exposed.
        unavailable, available = observations
        assert unavailable[:9] == (
            date(2026, 7, 28),
            date(2026, 8, 3),
            "Navotas City",
            "RON 100",
            "COMMON PRICE",
            None,
            "PHP/liter",
            "not_available",
            "#N/A",
        )
        assert available[:9] == (
            date(2026, 7, 28),
            date(2026, 8, 3),
            "Taguig Cty",
            "DIESEL PLUS",
            "COMMON PRICE",
            Decimal("72.50"),
            "PHP/liter",
            "available",
            "72.50",
        )
        assert all(row[9] is not None for row in observations)
        assert (unavailable[10], unavailable[11]) == (revision_run_id, revision_run_id)
        assert (available[10], available[11]) == (revision_run_id, last_seen_run_id)
    finally:
        with psycopg.connect(migrated_db) as conn:
            conn.execute(f'DROP SCHEMA IF EXISTS "{target_schema}_staging" CASCADE')
            conn.execute(f'DROP SCHEMA IF EXISTS "{target_schema}_marts" CASCADE')
