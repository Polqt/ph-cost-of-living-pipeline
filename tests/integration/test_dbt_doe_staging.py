from __future__ import annotations

import os
import shutil
import subprocess
from datetime import date
from decimal import Decimal
from json import loads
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


def _run_dbt(
    database_url: str,
    target_schema: str,
    *arguments: str,
    target_path: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    executable = shutil.which("dbt")
    assert executable is not None, "dbt must be installed in the development dependency groups"
    command = [
        executable,
        *arguments,
        "--project-dir",
        str(DBT_PROJECT),
        "--profiles-dir",
        str(DBT_PROJECT),
        "--target",
        "ci",
    ]
    if target_path is not None:
        command.extend(("--target-path", str(target_path)))
    return subprocess.run(
        command,
        check=False,
        capture_output=True,
        text=True,
        env=_dbt_environment(database_url, target_schema),
    )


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
        result = _run_dbt(
            migrated_db,
            target_schema,
            "build",
            "--select",
            "stg_doe_ncr__observations",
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


@pytest.mark.integration
def test_dbt_doe_fact_builds_report_periods_and_propagates_revisions(
    migrated_db: str,
    tmp_path: Path,
) -> None:
    initial_run_id, correction_run_id, last_seen_run_id, as_of_run_id = (
        uuid4(),
        uuid4(),
        uuid4(),
        uuid4(),
    )
    target_schema = f"m4c_doe_test_{uuid4().hex[:12]}"
    target_path = tmp_path / "dbt-target"

    with psycopg.connect(migrated_db) as conn:
        for run_id in (initial_run_id, correction_run_id, last_seen_run_id, as_of_run_id):
            conn.execute(
                "INSERT INTO raw.ingestion_run (run_id, dataset, mode, status, finished_at)"
                " VALUES (%s, 'doe_ncr_retail_pump_prices', 'ingest', 'succeeded', now())",
                (run_id,),
            )
        conn.execute(
            "INSERT INTO raw.doe_ncr_observation_version"
            " (report_period_start, report_period_end, area_label_raw, product_label_raw,"
            " measure_label_raw, value, unit, value_status, raw_value_token,"
            " first_seen_run_id, last_seen_run_id)"
            " VALUES ('2020-12-03', '2020-12-03', 'Manila', 'RON 95', 'COMMON PRICE',"
            " 45.00, 'PHP/liter', 'available', '45.00', %s, %s)",
            (as_of_run_id, as_of_run_id),
        )
        conn.execute(
            "INSERT INTO raw.doe_ncr_observation_version"
            " (report_period_start, report_period_end, area_label_raw, product_label_raw,"
            " measure_label_raw, value, unit, value_status, raw_value_token,"
            " first_seen_run_id, last_seen_run_id, superseded_by_run_id)"
            " VALUES ('2026-07-28', '2026-08-03', 'Taguig Cty', 'DIESEL PLUS',"
            " 'COMMON PRICE', 70.00, 'PHP/liter', 'available', '70.00', %s, %s, %s)",
            (initial_run_id, initial_run_id, correction_run_id),
        )
        original_version = conn.execute(
            "INSERT INTO raw.doe_ncr_observation_version"
            " (report_period_start, report_period_end, area_label_raw, product_label_raw,"
            " measure_label_raw, value, unit, value_status, raw_value_token,"
            " first_seen_run_id, last_seen_run_id)"
            " VALUES ('2026-07-28', '2026-08-03', 'Taguig Cty', 'DIESEL PLUS',"
            " 'COMMON PRICE', 72.50, 'PHP/liter', 'available', '72.50', %s, %s)"
            " RETURNING version_id",
            (correction_run_id, last_seen_run_id),
        ).fetchone()
        assert original_version is not None
        original_version_id = original_version[0]
        conn.execute(
            "INSERT INTO raw.doe_ncr_observation_version"
            " (report_period_start, report_period_end, area_label_raw, product_label_raw,"
            " measure_label_raw, value, unit, value_status, raw_value_token,"
            " first_seen_run_id, last_seen_run_id)"
            " VALUES ('2026-07-28', '2026-08-03', 'Navotas City', 'RON 100',"
            " 'COMMON PRICE', NULL, 'PHP/liter', 'not_available', '#N/A', %s, %s)",
            (correction_run_id, correction_run_id),
        )

    try:
        result = _run_dbt(migrated_db, target_schema, "build", target_path=target_path)
        assert result.returncode == 0, result.stdout + result.stderr

        with psycopg.connect(migrated_db) as conn:
            fact_rows = conn.execute(
                f"SELECT report_period_start, report_period_end, area_label_raw,"
                f" product_label_raw, measure_label_raw, common_price, unit,"
                f" value_status, raw_value_token, version_id, first_seen_run_id,"
                f' last_seen_run_id FROM "{target_schema}_marts".fct_doe_ncr_reported_prices'
                " ORDER BY report_period_start, area_label_raw"
            ).fetchall()
            materializations: dict[str, str] = dict(
                conn.execute(
                    "SELECT table_name, table_type FROM information_schema.tables"
                    " WHERE table_schema IN (%s, %s)",
                    (f"{target_schema}_staging", f"{target_schema}_marts"),
                ).fetchall()
            )

        assert materializations["stg_doe_ncr__observations"] == "VIEW"
        assert materializations["fct_doe_ncr_reported_prices"] == "BASE TABLE"
        assert len(fact_rows) == 3
        as_of, unavailable, interval = fact_rows
        assert as_of[:9] == (
            date(2020, 12, 3),
            date(2020, 12, 3),
            "Manila",
            "RON 95",
            "COMMON PRICE",
            Decimal("45.00"),
            "PHP/liter",
            "available",
            "45.00",
        )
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
        assert interval[:9] == (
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
        assert interval[9:] == (
            original_version_id,
            correction_run_id,
            last_seen_run_id,
        )

        with psycopg.connect(migrated_db) as conn:
            conn.execute(
                "UPDATE raw.doe_ncr_observation_version SET superseded_by_run_id = %s"
                " WHERE version_id = %s AND superseded_by_run_id IS NULL",
                (last_seen_run_id, original_version_id),
            )
            corrected_version = conn.execute(
                "INSERT INTO raw.doe_ncr_observation_version"
                " (report_period_start, report_period_end, area_label_raw, product_label_raw,"
                " measure_label_raw, value, unit, value_status, raw_value_token,"
                " first_seen_run_id, last_seen_run_id)"
                " VALUES ('2026-07-28', '2026-08-03', 'Taguig Cty', 'DIESEL PLUS',"
                " 'COMMON PRICE', 73.00, 'PHP/liter', 'available', '73.00', %s, %s)"
                " RETURNING version_id",
                (last_seen_run_id, last_seen_run_id),
            ).fetchone()
            assert corrected_version is not None
            corrected_version_id = corrected_version[0]
            staged_revision = conn.execute(
                f'SELECT version_id, common_price FROM "{target_schema}_staging"'
                ".stg_doe_ncr__observations WHERE area_label_raw = 'Taguig Cty'"
            ).fetchone()

        assert staged_revision == (corrected_version_id, Decimal("73.00"))
        revised_build = _run_dbt(migrated_db, target_schema, "build", target_path=target_path)
        assert revised_build.returncode == 0, revised_build.stdout + revised_build.stderr

        with psycopg.connect(migrated_db) as conn:
            revised_fact = conn.execute(
                f"SELECT common_price, version_id, first_seen_run_id, last_seen_run_id"
                f' FROM "{target_schema}_marts".fct_doe_ncr_reported_prices'
                " WHERE area_label_raw = 'Taguig Cty'"
            ).fetchone()
        assert revised_fact == (
            Decimal("73.00"),
            corrected_version_id,
            last_seen_run_id,
            last_seen_run_id,
        )

        docs = _run_dbt(migrated_db, target_schema, "docs", "generate", target_path=target_path)
        assert docs.returncode == 0, docs.stdout + docs.stderr
        manifest = loads((target_path / "manifest.json").read_text(encoding="utf-8"))
        models = manifest["nodes"]
        staging_node = models["model.phcol_cpi_analytics.stg_doe_ncr__observations"]
        fact_node = models["model.phcol_cpi_analytics.fct_doe_ncr_reported_prices"]
        assert staging_node["description"]
        assert fact_node["description"]
        assert (
            "source.phcol_cpi_analytics.raw.doe_ncr_observation_version"
            in staging_node["depends_on"]["nodes"]
        )
        assert staging_node["unique_id"] in fact_node["depends_on"]["nodes"]
        assert (target_path / "index.html").is_file()
    finally:
        with psycopg.connect(migrated_db) as conn:
            conn.execute(f'DROP SCHEMA IF EXISTS "{target_schema}_staging" CASCADE')
            conn.execute(f'DROP SCHEMA IF EXISTS "{target_schema}_marts" CASCADE')
