"""Execute the PSA-to-dbt DAG against fixtures and a real PostgreSQL test database."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID, uuid4

import httpx

# These imports are provided by the dedicated Airflow image, not the default uv environment.
import pendulum  # type: ignore[import-not-found]
import psycopg
from airflow.models import DagBag  # type: ignore[import-not-found]
from airflow.utils.state import DagRunState, TaskInstanceState  # type: ignore[import-not-found]
from psycopg.conninfo import make_conninfo
from psycopg.sql import SQL, Identifier
from pydantic import SecretStr

from phcol.core.settings import Settings
from phcol.db.migrate import migrate
from phcol.pipeline.airflow_ingestion import run_psa_ingestion
from tests.support.fake_pxweb import FakePxWeb


def main() -> None:
    test_database_url = make_conninfo(
        os.environ["PHCOL_DATABASE_URL"], host="postgres", dbname="phcol_test"
    )
    with psycopg.connect(test_database_url, autocommit=True) as conn:
        conn.execute("DROP SCHEMA IF EXISTS raw CASCADE")
    migrate(test_database_url)

    target_schema = f"m2a_test_{uuid4().hex[:12]}"
    os.environ["POSTGRES_DB"] = "phcol_test"
    os.environ["DBT_HOST"] = "postgres"
    os.environ["DBT_SCHEMA"] = target_schema
    source = FakePxWeb()
    dag_bag = DagBag(dag_folder="/opt/airflow/dags")
    dag = dag_bag.get_dag("psa_cpi_monthly")
    if dag is None or dag_bag.import_errors:
        raise RuntimeError(f"DAG load failed: {dag_bag.import_errors}")

    ingestion_task = dag.get_task("ingest_psa_cpi")
    dbt_task = dag.get_task("build_dbt")
    assert str(dag.schedule) == "0 2 10 * *"
    assert str(dag.timezone) == "Asia/Manila"
    assert dag.catchup is False
    assert dag.max_active_runs == 1
    assert {task.task_id for task in dag.tasks} == {"ingest_psa_cpi", "build_dbt"}
    assert dbt_task.upstream_task_ids == {ingestion_task.task_id}
    assert ingestion_task.retries == 1
    assert ingestion_task.retry_delay.total_seconds() == 900
    assert ingestion_task.execution_timeout.total_seconds() == 2700
    assert dbt_task.retries == 1
    assert dbt_task.retry_delay.total_seconds() == 300
    assert dbt_task.execution_timeout.total_seconds() == 1800

    ingestion_callable = ingestion_task.python_callable
    ingestion_module = sys.modules[ingestion_callable.__module__]
    retry_task_instance = SimpleNamespace(
        task_id="ingest_psa_cpi",
        try_number=1,
    )
    retry_context = {
        "params": {},
        "dag_run": SimpleNamespace(dag_id=dag.dag_id, run_id="manual__retry-correlation"),
        "task_instance": retry_task_instance,
    }
    with (
        patch.object(ingestion_module, "get_current_context", return_value=retry_context),
        patch("phcol.pipeline.airflow_ingestion.run_psa_ingestion") as mocked_ingestion,
    ):
        ingestion_callable()
        retry_task_instance.try_number = 2
        ingestion_callable()
    retry_application_run_ids = [call.kwargs["run_id"] for call in mocked_ingestion.call_args_list]
    assert len(retry_application_run_ids) == 2
    assert len(set(retry_application_run_ids)) == 2
    print("airflow_retry_application_run_ids=" + ",".join(map(str, retry_application_run_ids)))

    with tempfile.TemporaryDirectory() as landing_directory:
        settings = Settings(
            database_url=SecretStr(test_database_url),
            landing_root=Path(landing_directory),
            raw_storage_backend="filesystem",
        )

        attempt_run_ids: list[UUID] = []

        def ingest_fixture(
            *, run_id: UUID, start: str | None = None, end: str | None = None
        ) -> str:
            attempt_run_ids.append(run_id)
            return run_psa_ingestion(
                run_id=run_id,
                start=start,
                end=end,
                settings=settings,
                transport=source.transport(),
            )

        with patch(
            "phcol.pipeline.airflow_ingestion.run_psa_ingestion", side_effect=ingest_fixture
        ):
            first_logical_date = pendulum.now("UTC").subtract(minutes=2)
            first_run = dag.test(logical_date=first_logical_date)
            second_run = dag.test(logical_date=first_logical_date.add(minutes=1))

    assert first_run is not None and first_run.state == DagRunState.SUCCESS
    assert second_run is not None and second_run.state == DagRunState.SUCCESS
    assert len(source.requests) == 12

    with psycopg.connect(test_database_url) as conn:
        runs = conn.execute(
            "SELECT status, versions_inserted, observations_unchanged"
            " FROM raw.ingestion_run ORDER BY started_at, run_id"
        ).fetchall()
        observation_counts = conn.execute(
            "SELECT count(*), count(*) FILTER (WHERE superseded_by_run_id IS NULL)"
            " FROM raw.psa_cpi_observation_version"
        ).fetchone()
        monthly_count = conn.execute(
            SQL("SELECT count(*) FROM {}.fct_cpi_monthly").format(
                Identifier(f"{target_schema}_marts")
            )
        ).fetchone()
        annual_count = conn.execute(
            SQL("SELECT count(*) FROM {}.fct_cpi_annual_average").format(
                Identifier(f"{target_schema}_marts")
            )
        ).fetchone()

    assert runs == [("succeeded", 3640, 0), ("succeeded", 0, 3640)]
    assert observation_counts == (3640, 3640)
    assert monthly_count == (3360,)
    assert annual_count == (280,)

    dag.get_task("ingest_psa_cpi").retries = 0
    dag.get_task("build_dbt").retries = 0
    failed_source = FakePxWeb()
    failed_source.data_faults = [httpx.Response(400, content=b"rejected query")]

    def failed_ingestion_fixture(
        *, run_id: UUID, start: str | None = None, end: str | None = None
    ) -> str:
        attempt_run_ids.append(run_id)
        return run_psa_ingestion(
            run_id=run_id,
            start=start,
            end=end,
            settings=settings,
            transport=failed_source.transport(),
        )

    with (
        patch(
            "phcol.pipeline.airflow_ingestion.run_psa_ingestion",
            side_effect=failed_ingestion_fixture,
        ),
        patch("phcol.pipeline.airflow_dbt.run_dbt_build") as dbt_after_ingestion_failure,
    ):
        failed_ingestion_run = dag.test(logical_date=first_logical_date.add(minutes=2))
    ingestion_failure_states = {
        task_instance.task_id: task_instance.state
        for task_instance in failed_ingestion_run.get_task_instances()
    }
    assert failed_ingestion_run.state == DagRunState.FAILED
    assert ingestion_failure_states["build_dbt"] == TaskInstanceState.UPSTREAM_FAILED
    dbt_after_ingestion_failure.assert_not_called()
    with psycopg.connect(test_database_url) as conn:
        failed_application_run = conn.execute(
            "SELECT status, error_class FROM raw.ingestion_run WHERE run_id = %s",
            (attempt_run_ids[-1],),
        ).fetchone()
    assert failed_application_run == ("failed", "source_rejected")

    with (
        patch(
            "phcol.pipeline.airflow_ingestion.run_psa_ingestion",
            side_effect=ingest_fixture,
        ),
        patch(
            "phcol.pipeline.airflow_dbt.run_dbt_build",
            side_effect=subprocess.CalledProcessError(1, ["dbt", "build"]),
        ) as failed_dbt,
    ):
        failed_dbt_run = dag.test(logical_date=first_logical_date.add(minutes=3))
    dbt_failure_states = {
        task_instance.task_id: task_instance.state
        for task_instance in failed_dbt_run.get_task_instances()
    }
    assert failed_dbt_run.state == DagRunState.FAILED
    assert dbt_failure_states["build_dbt"] == TaskInstanceState.FAILED
    assert failed_dbt.call_count == 1

    print("airflow_attempt_application_run_ids=" + ",".join(map(str, attempt_run_ids)))

    with psycopg.connect(test_database_url) as conn:
        for suffix in ("staging", "marts"):
            conn.execute(
                SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(
                    Identifier(f"{target_schema}_{suffix}")
                )
            )


if __name__ == "__main__":
    main()
