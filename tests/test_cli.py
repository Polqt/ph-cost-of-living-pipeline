import json
from pathlib import Path

import pytest

from phcol.cli import main


def test_missing_database_setting_exits_2_naming_the_variable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)  # no .env here
    monkeypatch.delenv("PHCOL_DATABASE_URL", raising=False)

    assert main(["migrate"]) == 2

    assert "PHCOL_DATABASE_URL" in capsys.readouterr().err


def test_command_failure_exits_1_with_json_error_event(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    # Port 1 on localhost: connection refused immediately, no server needed.
    monkeypatch.setenv("PHCOL_DATABASE_URL", "postgresql://u:secret-pw@127.0.0.1:1/db")

    assert main(["migrate"]) == 1

    out = capsys.readouterr().out
    error = json.loads(out.strip().splitlines()[-1])
    assert error["level"] == "ERROR"
    assert error["event"] == "command_failed"
    assert error["command"] == "migrate"
    assert "secret-pw" not in out
