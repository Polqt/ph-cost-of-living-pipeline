import shutil
import subprocess
from pathlib import Path

import pytest

from phcol.pipeline import airflow_dbt


def test_dbt_adapter_runs_full_dev_build_without_shell(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[list[str], dict[str, object]]] = []

    def fake_run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append((command, kwargs))
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    monkeypatch.setattr(shutil, "which", lambda _name: "C:/test/dbt.exe")
    monkeypatch.setattr(subprocess, "run", fake_run)

    airflow_dbt.run_dbt_build()

    project_dir = Path(airflow_dbt.__file__).resolve().parents[3] / "dbt"
    command, kwargs = calls[0]
    assert command == [
        "C:/test/dbt.exe",
        "build",
        "--project-dir",
        str(project_dir),
        "--profiles-dir",
        str(project_dir),
        "--target",
        "dev",
    ]
    assert kwargs == {"cwd": project_dir.parent, "check": True}


def test_dbt_adapter_propagates_nonzero_exit(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail_run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        raise subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(subprocess, "run", fail_run)

    with pytest.raises(subprocess.CalledProcessError):
        airflow_dbt.run_dbt_build()
