"""Scheduled current-snapshot ingestion for the implemented PSA CPI dataset."""

from __future__ import annotations

import logging
from datetime import timedelta

import pendulum
from airflow.sdk import DAG, Param, get_current_context, task

from phcol.pipeline.airflow_ingestion import ingestion_bounds_from_params

log = logging.getLogger(__name__)


@task(
    task_id="ingest_psa_cpi",
    retries=1,
    retry_delay=timedelta(minutes=15),
    execution_timeout=timedelta(minutes=45),
)
def ingest_psa_cpi() -> str:
    context = get_current_context()
    dag_run = context["dag_run"]
    task_instance = context["task_instance"]
    start, end = ingestion_bounds_from_params(context["params"])
    log.info(
        "airflow_ingestion_started",
        extra={
            "airflow_dag_id": dag_run.dag_id,
            "airflow_run_id": dag_run.run_id,
            "airflow_task_id": task_instance.task_id,
            "airflow_try_number": task_instance.try_number,
            "start": start,
            "end": end,
        },
    )

    from phcol.pipeline.airflow_ingestion import run_psa_ingestion

    application_run_id = run_psa_ingestion(start=start, end=end)
    log.info(
        "airflow_ingestion_succeeded",
        extra={
            "airflow_dag_id": dag_run.dag_id,
            "airflow_run_id": dag_run.run_id,
            "airflow_task_id": task_instance.task_id,
            "airflow_try_number": task_instance.try_number,
            "application_run_id": application_run_id,
        },
    )
    return application_run_id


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
    ingest_psa_cpi()
