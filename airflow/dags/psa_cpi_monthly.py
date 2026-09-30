"""Scheduled current-snapshot ingestion for the implemented PSA CPI dataset."""

from __future__ import annotations

import logging
import subprocess
from datetime import timedelta
from uuid import uuid4

import pendulum
from airflow.sdk import DAG, Param, get_current_context, task

from phcol.pipeline.airflow_ingestion import ingestion_bounds_from_params

log = logging.getLogger(__name__)


def _airflow_task_fields() -> dict[str, str | int]:
    context = get_current_context()
    dag_run = context["dag_run"]
    task_instance = context["task_instance"]
    return {
        "airflow_dag_id": str(dag_run.dag_id),
        "airflow_run_id": str(dag_run.run_id),
        "airflow_task_id": str(task_instance.task_id),
        "airflow_try_number": int(task_instance.try_number),
    }


def _log_airflow_event(event: str, *, error: bool = False, **fields: str | int | None) -> None:
    rendered_fields = " ".join(f"{name}={value}" for name, value in fields.items())
    if error:
        log.exception("%s %s", event, rendered_fields, extra=fields)
    else:
        log.info("%s %s", event, rendered_fields, extra=fields)


@task(
    task_id="ingest_psa_cpi",
    retries=1,
    retry_delay=timedelta(minutes=15),
    execution_timeout=timedelta(minutes=60),  # > worst-case HTTP retries (~50 min per year)
)
def ingest_psa_cpi() -> str:
    context = get_current_context()
    start, end = ingestion_bounds_from_params(context["params"])
    application_run_id = uuid4()
    application_run_id_text = str(application_run_id)
    _log_airflow_event(
        "airflow_ingestion_started",
        **_airflow_task_fields(),
        application_run_id=application_run_id_text,
        start=start,
        end=end,
    )

    from phcol.pipeline.airflow_ingestion import run_psa_ingestion

    try:
        run_psa_ingestion(run_id=application_run_id, start=start, end=end)
    except Exception as error:
        from phcol.pipeline.ingest import error_class_for

        _log_airflow_event(
            "airflow_ingestion_failed",
            error=True,
            **_airflow_task_fields(),
            application_run_id=application_run_id_text,
            error_class=error_class_for(error),
            exception_type=type(error).__name__,
        )
        raise
    _log_airflow_event(
        "airflow_ingestion_succeeded",
        **_airflow_task_fields(),
        application_run_id=application_run_id_text,
    )
    return application_run_id_text


@task(
    task_id="build_dbt",
    retries=1,
    retry_delay=timedelta(minutes=5),
    execution_timeout=timedelta(minutes=30),
)
def build_dbt(application_run_id: str) -> None:
    _log_airflow_event(
        "airflow_dbt_build_started",
        **_airflow_task_fields(),
        application_run_id=application_run_id,
    )

    from phcol.pipeline.airflow_dbt import run_dbt_build

    try:
        run_dbt_build()
    except (subprocess.CalledProcessError, OSError) as error:
        _log_airflow_event(
            "airflow_dbt_build_failed",
            error=True,
            **_airflow_task_fields(),
            application_run_id=application_run_id,
            return_code=error.returncode
            if isinstance(error, subprocess.CalledProcessError)
            else None,
        )
        raise

    _log_airflow_event(
        "airflow_dbt_build_succeeded",
        **_airflow_task_fields(),
        application_run_id=application_run_id,
    )


with DAG(
    dag_id="psa_cpi_monthly",
    description="Ingest the current PSA CPI snapshot once per release cycle.",
    schedule="0 2 10 * *",
    start_date=pendulum.datetime(2026, 1, 1, tz="Asia/Manila"),
    catchup=False,
    max_active_runs=1,
    params={
        "start": Param(
            default=None,
            type=["null", "string"],
            description="Optional YYYY-MM lower bound for one manual whole-year run.",
        ),
        "end": Param(
            default=None,
            type=["null", "string"],
            description="Optional YYYY-MM upper bound for one manual whole-year run.",
        ),
    },
    tags=["psa", "cpi"],
) as dag:
    ingestion = ingest_psa_cpi()
    build_dbt(ingestion)
