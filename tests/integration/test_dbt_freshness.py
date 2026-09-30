import json
import os
import shutil
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DBT_PROJECT = PROJECT_ROOT / "dbt"


@pytest.mark.integration
@pytest.mark.parametrize(
    ("age_days", "expected_status", "expected_returncode", "warn_override", "error_override"),
    [
        pytest.param(10, "pass", 0, None, None, id="fresh-defaults"),
        pytest.param(60, "warn", 0, None, None, id="warning-defaults"),
        pytest.param(80, "error", 1, None, None, id="error-defaults"),
        pytest.param(20, "warn", 0, 10, 30, id="environment-overrides"),
    ],
)
def test_dbt_freshness_uses_only_successful_psa_ingest_runs(
    migrated_db: str,
    tmp_path: Path,
    age_days: int,
    expected_status: str,
    expected_returncode: int,
    warn_override: int | None,
    error_override: int | None,
) -> None:
    stale_ingest_id, replay_id, failed_ingest_id = uuid4(), uuid4(), uuid4()
    now = datetime.now(UTC)
    old_finished = now - timedelta(days=age_days)
    target_path = tmp_path / "dbt-target"

    with psycopg.connect(migrated_db) as conn:
        conn.execute(
            "INSERT INTO raw.ingestion_run"
            " (run_id, dataset, mode, status, finished_at)"
            " VALUES (%s, 'psa_cpi_2018_newgeo', 'ingest', 'succeeded', %s)",
            (stale_ingest_id, old_finished),
        )
        conn.execute(
            "INSERT INTO raw.ingestion_run"
            " (run_id, dataset, mode, status, replay_of_run_id, finished_at)"
            " VALUES (%s, 'psa_cpi_2018_newgeo', 'replay', 'succeeded', %s, %s)",
            (replay_id, stale_ingest_id, now),
        )
        conn.execute(
            "INSERT INTO raw.ingestion_run"
            " (run_id, dataset, mode, status, finished_at, error_class)"
            " VALUES (%s, 'psa_cpi_2018_newgeo', 'ingest', 'failed', %s, 'network_error')",
            (failed_ingest_id, now),
        )

    executable = shutil.which("dbt")
    assert executable is not None, "dbt must be installed in the development dependency groups"
    settings = conninfo_to_dict(migrated_db)
    env = os.environ.copy()
    env.pop("DBT_PSA_CPI_FRESHNESS_WARN_DAYS", None)
    env.pop("DBT_PSA_CPI_FRESHNESS_ERROR_DAYS", None)
    if warn_override is not None:
        env["DBT_PSA_CPI_FRESHNESS_WARN_DAYS"] = str(warn_override)
    if error_override is not None:
        env["DBT_PSA_CPI_FRESHNESS_ERROR_DAYS"] = str(error_override)
    env.update(
        {
            "DBT_HOST": str(settings.get("host") or "127.0.0.1"),
            "POSTGRES_PORT": str(settings.get("port") or 5432),
            "POSTGRES_USER": str(settings["user"]),
            "POSTGRES_PASSWORD": str(settings.get("password") or ""),
            "POSTGRES_DB": str(settings["dbname"]),
            "DBT_SCHEMA": f"m2a_freshness_{uuid4().hex[:12]}",
        }
    )
    result = subprocess.run(
        [
            executable,
            "source",
            "freshness",
            "--project-dir",
            str(DBT_PROJECT),
            "--profiles-dir",
            str(DBT_PROJECT),
            "--target",
            "dev",
            "--target-path",
            str(target_path),
        ],
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )

    assert result.returncode == expected_returncode, result.stdout + result.stderr
    source_results = json.loads((target_path / "sources.json").read_text(encoding="utf-8"))
    freshness_result = source_results["results"][0]
    assert freshness_result["status"] == expected_status
    assert freshness_result["max_loaded_at"] == old_finished.isoformat()
    expected_warn_days = warn_override if warn_override is not None else 45
    expected_error_days = error_override if error_override is not None else 75
    assert freshness_result["criteria"]["warn_after"] == {
        "count": expected_warn_days,
        "period": "day",
    }
    assert freshness_result["criteria"]["error_after"] == {
        "count": expected_error_days,
        "period": "day",
    }

    docs_result = subprocess.run(
        [
            executable,
            "docs",
            "generate",
            "--project-dir",
            str(DBT_PROJECT),
            "--profiles-dir",
            str(DBT_PROJECT),
            "--target",
            "dev",
            "--target-path",
            str(target_path),
        ],
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )
    assert docs_result.returncode == 0, docs_result.stdout + docs_result.stderr
    manifest = json.loads((target_path / "manifest.json").read_text(encoding="utf-8"))
    sources = manifest["sources"]
    assert any(source["name"] == "psa_cpi_observation_version" for source in sources.values())
    staging_model = next(
        model
        for model in manifest["nodes"].values()
        if model["name"] == "stg_psa_cpi__observations"
    )
    assert any(
        "source." in node and "psa_cpi_observation_version" in node
        for node in staging_model["depends_on"]["nodes"]
    )
    monthly_model = next(
        model for model in manifest["nodes"].values() if model["name"] == "fct_cpi_monthly"
    )
    assert any("stg_psa_cpi__observations" in node for node in monthly_model["depends_on"]["nodes"])
    annual_model = next(
        model for model in manifest["nodes"].values() if model["name"] == "fct_cpi_annual_average"
    )
    assert any("stg_psa_cpi__observations" in node for node in annual_model["depends_on"]["nodes"])
    model_materializations = {
        model["name"]: (model["config"]["materialized"], model["description"])
        for model in manifest["nodes"].values()
        if model["resource_type"] == "model"
    }
    assert model_materializations["stg_psa_cpi__observations"][0] == "view"
    assert model_materializations["dim_month"][0] == "view"
    assert model_materializations["fct_cpi_monthly"][0] == "table"
    assert model_materializations["fct_cpi_annual_average"][0] == "table"
    assert all(description.strip() for _, description in model_materializations.values())
    assert (target_path / "catalog.json").is_file()
