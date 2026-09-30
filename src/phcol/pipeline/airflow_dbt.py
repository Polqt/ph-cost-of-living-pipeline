"""Invoke the project's existing dbt build from an Airflow task."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path


def run_dbt_build() -> None:
    """Run all configured dbt models and tests for the local dev target."""
    executable = shutil.which("dbt")
    if executable is None:
        raise FileNotFoundError("dbt executable is not available on PATH")
    project_dir = Path(__file__).resolve().parents[3] / "dbt"
    subprocess.run(  # noqa: S603 - fixed dbt command; project paths come from this package location.
        [
            executable,
            "build",
            "--project-dir",
            str(project_dir),
            "--profiles-dir",
            str(project_dir),
            "--target",
            "dev",
        ],
        cwd=project_dir.parent,
        check=True,
    )
