"""Execute the PSA-to-dbt DAG against fixtures and a real PostgreSQL test database."""

from __future__ import annotations

import logging
import os
import tempfile
from datetime import timedelta
from pathlib import Path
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


class _AirflowEvents(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        if record.getMessage().startswith("airflow_"):
            self.records.append(record)

    def run_ids(self, event: str) -> list[str]:
        return [
            str(getattr(r, "application_run_id", None))
            for r in self.records
            if r.getMessage().split(" ", 1)[0] == event
        ]


def main() -> None:
    events = _AirflowEvents()
    logging.getLogger().addHandler(events)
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
    assert ingestion_task.execution_timeout.total_seconds() == 3600
    assert dbt_task.retries == 1
    assert dbt_task.retry_delay.total_seconds() == 300
    assert dbt_task.execution_timeout.total_seconds() == 1800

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
    first_id = str(attempt_run_ids[0])
    for event in (
        "airflow_ingestion_started",
        "airflow_ingestion_succeeded",
        "airflow_dbt_build_started",
        "airflow_dbt_build_succeeded",
    ):
        assert first_id in events.run_ids(event), f"{event} lacks application_run_id {first_id}"
    with psycopg.connect(test_database_url) as conn:
        assert conn.execute(
            "SELECT status FROM raw.ingestion_run WHERE run_id = %s", (attempt_run_ids[0],)
        ).fetchone() == ("succeeded",)
    print(f"airflow_correlation_verified application_run_id={first_id}")
    assert observation_counts == (3640, 3640)
    assert monthly_count == (3360,)
    assert annual_count == (280,)

    ingestion_task.retry_delay = timedelta(0)
    retry_source = FakePxWeb()
    retry_source.data_faults = [httpx.Response(400, content=b"rejected once")]
    retry_attempt_start = len(attempt_run_ids)

    def retry_fixture(*, run_id: UUID, start: str | None = None, end: str | None = None) -> str:
        attempt_run_ids.append(run_id)
        return run_psa_ingestion(
            run_id=run_id,
            start=start,
            end=end,
            settings=settings,
            transport=retry_source.transport(),
        )

    with patch("phcol.pipeline.airflow_ingestion.run_psa_ingestion", side_effect=retry_fixture):
        retried_run = dag.test(logical_date=first_logical_date.add(minutes=4))
    retry_ids = attempt_run_ids[retry_attempt_start:]
    retried_ingestion = next(
        ti for ti in retried_run.get_task_instances() if ti.task_id == "ingest_psa_cpi"
    )
    assert retried_run.state == DagRunState.SUCCESS
    assert retried_ingestion.try_number == 2
    assert len(retry_ids) == 2 and len(set(retry_ids)) == 2
    with psycopg.connect(test_database_url) as conn:
        retry_rows = conn.execute(
            "SELECT status, error_class FROM raw.ingestion_run WHERE run_id = ANY(%s)"
            " ORDER BY started_at",
            (retry_ids,),
        ).fetchall()
    assert retry_rows == [("failed", "source_rejected"), ("succeeded", None)]
    for retry_id in map(str, retry_ids):
        assert retry_id in events.run_ids("airflow_ingestion_started")
    print("airflow_retry_application_run_ids=" + ",".join(map(str, retry_ids)))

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

    with psycopg.connect(test_database_url) as conn:  # real dbt failure: cpi_base_year not_null
        conn.execute(
            "UPDATE raw.psa_cpi_observation_version SET source_table_id = '0012M4ACP99'"
            " WHERE ctid = (SELECT ctid FROM raw.psa_cpi_observation_version"
            " WHERE superseded_by_run_id IS NULL LIMIT 1)"
        )
    with patch("phcol.pipeline.airflow_ingestion.run_psa_ingestion", side_effect=ingest_fixture):
        failed_dbt_run = dag.test(logical_date=first_logical_date.add(minutes=3))
    dbt_failure_states = {
        task_instance.task_id: task_instance.state
        for task_instance in failed_dbt_run.get_task_instances()
    }
    assert failed_dbt_run.state == DagRunState.FAILED
    assert dbt_failure_states["ingest_psa_cpi"] == TaskInstanceState.SUCCESS
    assert dbt_failure_states["build_dbt"] == TaskInstanceState.FAILED
    assert str(attempt_run_ids[-1]) in events.run_ids("airflow_dbt_build_failed")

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
