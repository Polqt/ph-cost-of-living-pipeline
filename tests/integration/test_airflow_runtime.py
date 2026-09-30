"""Opt-in smoke test for the local Airflow Compose profile."""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
from pathlib import Path
from textwrap import dedent
from urllib.error import URLError
from urllib.request import urlopen

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
COMPOSE_FILES = (
    "-f",
    "docker-compose.yml",
    "-f",
    "docker-compose.object-storage.yml",
    "-f",
    "docker-compose.airflow.yml",
)
HEALTH_COMPONENTS = ("metadatabase", "scheduler", "dag_processor")

pytestmark = pytest.mark.airflow_runtime


def _compose(*arguments: str, airflow_profile: bool = True) -> str:
    command = ["docker", "compose", *COMPOSE_FILES]
    if airflow_profile:
        command.extend(("--profile", "airflow"))
    result = subprocess.run(
        [*command, *arguments],
        cwd=PROJECT_ROOT,
        check=False,
        capture_output=True,
        text=True,
        timeout=600,
    )
    if result.returncode:
        pytest.fail(f"Compose command failed:\n{result.stdout}\n{result.stderr}")
    return result.stdout.strip()


@pytest.fixture(scope="module")
def airflow_runtime_stack() -> None:
    if os.environ.get("PHCOL_TEST_AIRFLOW") != "1":
        pytest.skip("set PHCOL_TEST_AIRFLOW=1 to start the local Airflow and AIStor stack")

    default_services = _compose("config", "--services", airflow_profile=False).splitlines()
    assert not any(service.startswith("airflow-") for service in default_services)

    _compose("up", "-d", "--build")


def test_local_airflow_runtime_is_healthy_and_has_pipeline_tools(
    airflow_runtime_stack: None,
) -> None:
    published_address = _compose("port", "airflow-api-server", "8080")
    host, port = published_address.rsplit(":", maxsplit=1)
    assert host == "127.0.0.1", "Airflow API must be published on loopback only"
    assert port.isdigit(), "Airflow API must have a published TCP port"

    health_url = f"http://{published_address}/api/v2/monitor/health"
    deadline = time.monotonic() + 180
    health: dict[str, dict[str, str | None]] = {}
    while time.monotonic() < deadline:
        try:
            with urlopen(health_url, timeout=5) as response:
                health = json.load(response)
        except (OSError, ValueError, URLError):
            time.sleep(5)
            continue
        if all(
            health.get(component, {}).get("status") == "healthy" for component in HEALTH_COMPONENTS
        ):
            break
        time.sleep(5)
    else:
        pytest.fail(f"Airflow did not become healthy at {health_url}: {health}")

    assert all(health[component]["status"] == "healthy" for component in HEALTH_COMPONENTS)

    app_output = _compose(
        "exec",
        "-T",
        "airflow-api-server",
        "python",
        "-c",
        "from phcol.pipeline.ingest import ingest; print('pipeline import: ok')",
    )
    assert "pipeline import: ok" in app_output

    dbt_output = _compose("exec", "-T", "airflow-api-server", "dbt", "--version")
    assert "Core:" in dbt_output
    assert "Plugins:" in dbt_output


def test_psa_cpi_dag_has_the_approved_schedule_and_manual_bounds(
    airflow_runtime_stack: None,
) -> None:
    inspect_dag = dedent(
        """
        import json
        from airflow.models import DagBag

        bag = DagBag(dag_folder="/opt/airflow/dags")
        dag = bag.get_dag("psa_cpi_monthly")
        if dag is None or bag.import_errors:
            raise RuntimeError(f"DAG load failed: {bag.import_errors}")
        task = dag.get_task("ingest_psa_cpi")
        dbt_task = dag.get_task("build_dbt")
        print(json.dumps({
            "schedule": str(dag.schedule),
            "timezone": str(dag.timezone),
            "catchup": dag.catchup,
            "max_active_runs": dag.max_active_runs,
            "task_ids": [item.task_id for item in dag.tasks],
            "retries": task.retries,
            "retry_delay_seconds": task.retry_delay.total_seconds(),
            "timeout_seconds": task.execution_timeout.total_seconds(),
            "params": {name: param.value for name, param in dag.params.items()},
            "dbt_upstream_task_ids": sorted(dbt_task.upstream_task_ids),
            "dbt_retries": dbt_task.retries,
            "dbt_retry_delay_seconds": dbt_task.retry_delay.total_seconds(),
            "dbt_timeout_seconds": dbt_task.execution_timeout.total_seconds(),
        }))
        """
    )
    output = _compose("exec", "-T", "airflow-api-server", "python", "-c", inspect_dag)
    config = json.loads(output.splitlines()[-1])

    assert config == {
        "schedule": "0 2 10 * *",
        "timezone": "Asia/Manila",
        "catchup": False,
        "max_active_runs": 1,
        "task_ids": ["ingest_psa_cpi", "build_dbt"],
        "retries": 1,
        "retry_delay_seconds": 900.0,
        "timeout_seconds": 2700.0,
        "params": {"start": None, "end": None},
        "dbt_upstream_task_ids": ["ingest_psa_cpi"],
        "dbt_retries": 1,
        "dbt_retry_delay_seconds": 300.0,
        "dbt_timeout_seconds": 1800.0,
    }


def test_airflow_dag_runs_mocked_ingestion_then_dbt_and_replays_safely(
    airflow_runtime_stack: None,
) -> None:
    output = _compose(
        "exec",
        "-T",
        "airflow-api-server",
        "python",
        "-m",
        "tests.support.airflow_dag_run",
    )

    assert "airflow_dbt_build_succeeded" in output
    assert "airflow_run_id=manual__" in output
    assert "airflow_task_id=build_dbt" in output
    assert "airflow_dbt_build_failed airflow_dag_id=psa_cpi_monthly" in output
    attempt_ids_match = re.search(r"airflow_attempt_application_run_ids=([0-9a-f,-]+)", output)
    assert attempt_ids_match is not None
    attempt_ids = attempt_ids_match.group(1).split(",")
    assert len(attempt_ids) == 4 and len(set(attempt_ids)) == 4
    for application_run_id in attempt_ids:
        assert re.search(
            rf"airflow_ingestion_started[^\r\n]*airflow_dag_id=psa_cpi_monthly"
            rf"[^\r\n]*application_run_id={application_run_id}(?:\s|$)",
            output,
        )
    assert re.search(
        rf"airflow_ingestion_failed[^\r\n]*application_run_id={attempt_ids[2]}"
        rf"[^\r\n]*error_class=source_rejected(?:\s|$)",
        output,
    )
    for application_run_id in (attempt_ids[0], attempt_ids[1], attempt_ids[3]):
        assert re.search(
            rf"airflow_ingestion_succeeded[^\r\n]*application_run_id={application_run_id}(?:\s|$)",
            output,
        )
    for application_run_id in (attempt_ids[0], attempt_ids[1]):
        assert re.search(
            rf"airflow_dbt_build_succeeded[^\r\n]*application_run_id={application_run_id}(?:\s|$)",
            output,
        )
    assert re.search(
        rf"airflow_dbt_build_failed[^\r\n]*application_run_id={attempt_ids[3]}(?:\s|$)",
        output,
    )
    retry_ids_match = re.search(r"airflow_retry_application_run_ids=([0-9a-f,-]+)", output)
    assert retry_ids_match is not None
    retry_ids = retry_ids_match.group(1).split(",")
    assert len(retry_ids) == 2 and len(set(retry_ids)) == 2
    for try_number, application_run_id in enumerate(retry_ids, start=1):
        assert re.search(
            rf"airflow_ingestion_started[^\r\n]*airflow_run_id=manual__retry-correlation"
            rf"[^\r\n]*airflow_try_number={try_number}"
            rf"[^\r\n]*application_run_id={application_run_id}(?:\s|$)",
            output,
        )
