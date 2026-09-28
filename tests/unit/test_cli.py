import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from phcol.cli import main
from phcol.core.errors import InvalidRequest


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


@pytest.mark.parametrize(("start", "end"), [("2026-13", None), ("2026-02", "2026-01")])
def test_invalid_range_exits_2_before_network_or_database(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    start: str,
    end: str | None,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PHCOL_DATABASE_URL", "postgresql://u:p@127.0.0.1/db")
    monkeypatch.setattr("phcol.cli.new_http_client", lambda: pytest.fail("network opened"))

    argv = ["ingest", "--dataset", "psa_cpi_2018_newgeo", "--start", start]
    if end:
        argv.extend(["--end", end])
    assert main(argv) == 2

    error = capsys.readouterr().err
    assert ("valid YYYY-MM" if start == "2026-13" else "after end") in error


def test_unknown_dataset_exits_2_in_argument_parsing() -> None:
    with pytest.raises(SystemExit) as error:
        main(["ingest", "--dataset", "unknown"])
    assert error.value.code == 2


def test_start_before_scope_maps_to_exit_2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PHCOL_DATABASE_URL", "postgresql://u:p@127.0.0.1/db")

    @contextmanager
    def no_network() -> Iterator[object]:
        yield object()

    def too_early(*args: object, **kwargs: object) -> None:
        raise InvalidRequest("start is before 2026; use backcast tables")

    monkeypatch.setattr("phcol.cli.new_http_client", no_network)
    monkeypatch.setattr("phcol.cli.ingest", too_early)
    assert main(["ingest", "--dataset", "psa_cpi_2018_newgeo", "--start", "2025-12"]) == 2
    assert "backcast tables" in capsys.readouterr().err
