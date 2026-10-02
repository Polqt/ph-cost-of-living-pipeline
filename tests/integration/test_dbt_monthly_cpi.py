import os
import shutil
import subprocess
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict
from psycopg.sql import SQL, Identifier

SOURCE_TABLE_ID = "0012M4ACP22"
GEOGRAPHY = "PHILIPPINES"
COMMODITY = "0"
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DBT_PROJECT = PROJECT_ROOT / "dbt"


def _insert_observation(
    conn: psycopg.Connection[object],
    *,
    run_id: object,
    ref_period: str,
    value: str | None,
    status: str,
    ref_year: int = 2026,
    source_table_id: str = SOURCE_TABLE_ID,
    geography: str = GEOGRAPHY,
    commodity: str = COMMODITY,
    superseded_by_run_id: object | None = None,
) -> None:
    raw_value = value if value is not None else ".."
    conn.execute(
        "INSERT INTO raw.psa_cpi_observation_version"
        " (source_table_id, geography_name, commodity_code, ref_year, ref_period,"
        " value, value_status, raw_value, geography_label_raw, commodity_label_raw,"
        " commodity_name, first_seen_run_id, last_seen_run_id, superseded_by_run_id)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (
            source_table_id,
            geography,
            commodity,
            ref_year,
            ref_period,
            value,
            status,
            raw_value,
            GEOGRAPHY,
            "0 - ALL ITEMS",
            "ALL ITEMS",
            run_id,
            run_id,
            superseded_by_run_id,
        ),
    )


def _build_dbt(database_url: str, target_schema: str) -> subprocess.CompletedProcess[str]:
    executable = shutil.which("dbt")
    assert executable is not None, "dbt must be installed in the development dependency groups"
    return subprocess.run(
        [
            executable,
            "build",
            "--project-dir",
            str(DBT_PROJECT),
            "--profiles-dir",
            str(DBT_PROJECT),
            "--target",
            "dev",
        ],
        check=False,
        capture_output=True,
        text=True,
        env=_dbt_environment(database_url, target_schema),
    )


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
def test_dbt_monthly_cpi_uses_current_versions_and_preserves_unavailable_rows(
    migrated_db: str,
) -> None:
    prior_run_id, current_run_id, revision_run_id = uuid4(), uuid4(), uuid4()
    target_schema = f"m2a_test_{uuid4().hex[:12]}"
    with psycopg.connect(migrated_db) as conn:
        for run_id in (prior_run_id, current_run_id):
            conn.execute(
                "INSERT INTO raw.ingestion_run (run_id, dataset, mode, status, finished_at)"
                " VALUES (%s, 'psa_cpi_2018_newgeo', 'ingest', 'succeeded', now())",
                (run_id,),
            )
        _insert_observation(
            conn,
            run_id=prior_run_id,
            ref_period="Jan",
            value="120.0",
            status="available",
            superseded_by_run_id=current_run_id,
        )
        _insert_observation(
            conn,
            run_id=current_run_id,
            ref_period="Jan",
            value="128.4",
            status="available",
        )
        _insert_observation(
            conn,
            run_id=current_run_id,
            ref_period="Mar",
            value=None,
            status="not_available",
        )
        _insert_observation(
            conn,
            run_id=current_run_id,
            ref_period="Ave",
            value=None,
            status="not_available",
        )
        _insert_observation(
            conn,
            run_id=prior_run_id,
            ref_period="Ave",
            value="140.0",
            status="available",
            superseded_by_run_id=current_run_id,
        )
        _insert_observation(
            conn,
            run_id=current_run_id,
            ref_period="Ave",
            value="132.5",
            status="available",
            commodity="1",
        )

    try:
        result = _build_dbt(migrated_db, target_schema)
        assert result.returncode == 0, result.stdout + result.stderr

        with psycopg.connect(migrated_db) as conn:
            stage_count_row = conn.execute(
                f'SELECT count(*) FROM "{target_schema}_staging".stg_psa_cpi__observations'
            ).fetchone()
            stage_jan_row = conn.execute(
                f"SELECT source_table_id, cpi_base_year, cpi_value,"
                f" first_seen_run_id, last_seen_run_id"
                f' FROM "{target_schema}_staging".stg_psa_cpi__observations'
                " WHERE ref_period = 'Jan'"
            ).fetchone()
            stage_ave_period = conn.execute(
                f"SELECT month_number, month_start_date"
                f' FROM "{target_schema}_staging".stg_psa_cpi__observations'
                " WHERE ref_period = 'Ave' AND commodity_code = '0'"
            ).fetchone()
            monthly_rows = conn.execute(
                f"SELECT ref_period, cpi_value, value_status, month_start_date"
                f' FROM "{target_schema}_marts".fct_cpi_monthly'
                " ORDER BY month_start_date"
            ).fetchall()
            months = conn.execute(
                f'SELECT month_start_date, month_number FROM "{target_schema}_marts".dim_month'
                " ORDER BY month_start_date"
            ).fetchall()
            annual_rows = conn.execute(
                f"SELECT commodity_code, cpi_value, value_status, ref_period"
                f' FROM "{target_schema}_marts".fct_cpi_annual_average'
                " ORDER BY commodity_code"
            ).fetchall()
            materializations: dict[str, str] = dict(
                conn.execute(
                    "SELECT table_name, table_type FROM information_schema.tables"
                    " WHERE table_schema IN (%s, %s)",
                    (f"{target_schema}_staging", f"{target_schema}_marts"),
                ).fetchall()
            )
            raw_version_count = conn.execute(
                "SELECT count(*) FROM raw.psa_cpi_observation_version"
            ).fetchone()

        assert stage_count_row is not None
        assert stage_jan_row is not None
        assert stage_ave_period is not None
        assert raw_version_count is not None
        stage_count = stage_count_row[0]
        assert stage_count == 4
        assert materializations == {
            "stg_psa_cpi__observations": "VIEW",
            "stg_doe_ncr__observations": "VIEW",
            "dim_month": "VIEW",
            "fct_doe_ncr_reported_prices": "BASE TABLE",
            "fct_cpi_monthly": "BASE TABLE",
            "fct_cpi_annual_average": "BASE TABLE",
        }
        assert raw_version_count[0] == 6
        assert stage_jan_row == (
            SOURCE_TABLE_ID,
            2018,
            Decimal("128.4"),
            current_run_id,
            current_run_id,
        )
        assert stage_ave_period == (None, None)
        assert annual_rows == [
            ("0", None, "not_available", "Ave"),
            ("1", Decimal("132.5"), "available", "Ave"),
        ]
        assert [row[0] for row in monthly_rows] == ["Jan", "Mar"]
        assert monthly_rows[0][1] == Decimal("128.4")
        assert monthly_rows[0][2] == "available"
        assert monthly_rows[0][3].isoformat() == "2026-01-01"
        assert monthly_rows[1][1:3] == (None, "not_available")
        assert monthly_rows[1][3].isoformat() == "2026-03-01"
        assert [(row[1]) for row in months] == [1, 2, 3]
        assert all(row[0].year == 2026 for row in months)

        with psycopg.connect(migrated_db) as conn:
            conn.execute(
                "INSERT INTO raw.ingestion_run (run_id, dataset, mode, status, finished_at)"
                " VALUES (%s, 'psa_cpi_2018_newgeo', 'ingest', 'succeeded', now())",
                (revision_run_id,),
            )
            conn.execute(
                "UPDATE raw.psa_cpi_observation_version SET superseded_by_run_id = %s"
                " WHERE source_table_id = %s AND geography_name = %s"
                " AND commodity_code = '0' AND ref_year = 2026 AND ref_period = 'Ave'"
                " AND superseded_by_run_id IS NULL",
                (revision_run_id, SOURCE_TABLE_ID, GEOGRAPHY),
            )
            _insert_observation(
                conn,
                run_id=revision_run_id,
                ref_year=2026,
                ref_period="Ave",
                value="140.0",
                status="available",
            )

        result = _build_dbt(migrated_db, target_schema)
        assert result.returncode == 0, result.stdout + result.stderr
        with psycopg.connect(migrated_db) as conn:
            revised_annual_rows = conn.execute(
                f"SELECT commodity_code, cpi_value, value_status, ref_period"
                f' FROM "{target_schema}_marts".fct_cpi_annual_average'
                " ORDER BY commodity_code"
            ).fetchall()
        assert revised_annual_rows == [
            ("0", Decimal("140.0"), "available", "Ave"),
            ("1", Decimal("132.5"), "available", "Ave"),
        ]
    finally:
        with psycopg.connect(migrated_db) as conn:
            for suffix in ("staging", "marts"):
                conn.execute(
                    SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(
                        Identifier(f"{target_schema}_{suffix}")
                    )
                )


@pytest.mark.integration
def test_dbt_monthly_yoy_matches_prior_year_and_rebuilds_after_revision(
    migrated_db: str,
) -> None:
    initial_run_id, revision_run_id = uuid4(), uuid4()
    target_schema = f"m2a_test_{uuid4().hex[:12]}"
    with psycopg.connect(migrated_db) as conn:
        for run_id in (initial_run_id, revision_run_id):
            conn.execute(
                "INSERT INTO raw.ingestion_run (run_id, dataset, mode, status, finished_at)"
                " VALUES (%s, 'psa_cpi_2018_newgeo', 'ingest', 'succeeded', now())",
                (run_id,),
            )
        observations = [
            # Valid exact-month pair.
            (2025, "Dec", "100", "available", GEOGRAPHY, COMMODITY, SOURCE_TABLE_ID),
            (2026, "Dec", "110", "available", GEOGRAPHY, COMMODITY, SOURCE_TABLE_ID),
            # No prior January.
            (2026, "Jan", "115", "available", GEOGRAPHY, COMMODITY, SOURCE_TABLE_ID),
            # Prior value is unavailable.
            (2025, "Feb", None, "not_available", GEOGRAPHY, "1", SOURCE_TABLE_ID),
            (2026, "Feb", "115", "available", GEOGRAPHY, "1", SOURCE_TABLE_ID),
            # Current value is unavailable.
            (2025, "Mar", "100", "available", GEOGRAPHY, "2", SOURCE_TABLE_ID),
            (2026, "Mar", None, "not_available", GEOGRAPHY, "2", SOURCE_TABLE_ID),
            # Different geography must not match.
            (2025, "Apr", "100", "available", "NCR", "3", SOURCE_TABLE_ID),
            (2026, "Apr", "110", "available", GEOGRAPHY, "3", SOURCE_TABLE_ID),
            # Different commodity must not match.
            (2025, "Jun", "100", "available", GEOGRAPHY, "5", SOURCE_TABLE_ID),
            (2026, "Jun", "110", "available", GEOGRAPHY, "6", SOURCE_TABLE_ID),
            # Wrong prior month must not match.
            (2025, "Aug", "100", "available", GEOGRAPHY, "7", SOURCE_TABLE_ID),
            (2026, "Jul", "110", "available", GEOGRAPHY, "7", SOURCE_TABLE_ID),
            # Ave is not part of monthly inflation.
            (2025, "Ave", "100", "available", GEOGRAPHY, "8", SOURCE_TABLE_ID),
            (2026, "Ave", "110", "available", GEOGRAPHY, "8", SOURCE_TABLE_ID),
        ]
        for ref_year, period, value, status, geography, commodity, source_table_id in observations:
            _insert_observation(
                conn,
                run_id=initial_run_id,
                ref_year=ref_year,
                ref_period=period,
                value=value,
                status=status,
                geography=geography,
                commodity=commodity,
                source_table_id=source_table_id,
            )

    try:
        result = _build_dbt(migrated_db, target_schema)
        assert result.returncode == 0, result.stdout + result.stderr
        with psycopg.connect(migrated_db) as conn:
            dec_yoy = conn.execute(
                f'SELECT yoy_inflation_pct FROM "{target_schema}_marts".fct_cpi_monthly'
                " WHERE ref_year = 2026 AND ref_period = 'Dec'"
            ).fetchone()
            null_count = conn.execute(
                f'SELECT count(*) FROM "{target_schema}_marts".fct_cpi_monthly'
                " WHERE yoy_inflation_pct IS NULL"
            ).fetchone()
            monthly_ave_count = conn.execute(
                f'SELECT count(*) FROM "{target_schema}_marts".fct_cpi_monthly'
                " WHERE ref_period = 'Ave'"
            ).fetchone()
            old_version = conn.execute(
                "SELECT version_id FROM raw.psa_cpi_observation_version"
                " WHERE source_table_id = %s AND geography_name = %s"
                " AND commodity_code = %s AND ref_year = 2025 AND ref_period = 'Dec'"
                " AND superseded_by_run_id IS NULL",
                (SOURCE_TABLE_ID, GEOGRAPHY, COMMODITY),
            ).fetchone()
            assert old_version is not None
            conn.execute(
                "UPDATE raw.psa_cpi_observation_version SET superseded_by_run_id = %s"
                " WHERE version_id = %s",
                (revision_run_id, old_version[0]),
            )
            _insert_observation(
                conn,
                run_id=revision_run_id,
                ref_year=2025,
                ref_period="Dec",
                value="105",
                status="available",
            )

        result = _build_dbt(migrated_db, target_schema)
        assert result.returncode == 0, result.stdout + result.stderr
        with psycopg.connect(migrated_db) as conn:
            revised_dec_yoy = conn.execute(
                f'SELECT yoy_inflation_pct FROM "{target_schema}_marts".fct_cpi_monthly'
                " WHERE ref_year = 2026 AND ref_period = 'Dec'"
            ).fetchone()

        assert dec_yoy == (Decimal("10.0"),)
        assert null_count == (12,)
        assert monthly_ave_count == (0,)
        assert revised_dec_yoy == (Decimal("4.8"),)
    finally:
        with psycopg.connect(migrated_db) as conn:
            for suffix in ("staging", "marts"):
                conn.execute(
                    SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(
                        Identifier(f"{target_schema}_{suffix}")
                    )
                )
