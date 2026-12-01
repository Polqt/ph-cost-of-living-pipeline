import json
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from pathlib import Path

import pytest
from pydantic import SecretStr

from phcol.cli import main
from phcol.core.errors import InvalidRequest
from phcol.core.settings import Settings
from phcol.doe import DATASET as DOE_DATASET
from phcol.pipeline.migration import MigrationRecord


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


def test_doe_ingest_cli_routes_the_selected_month_to_doe_application(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = Settings(
        database_url=SecretStr("postgresql://test:test@127.0.0.1/test"), landing_root=tmp_path
    )
    storage = object()
    client = object()
    captured: dict[str, object] = {}

    def ingest_doe(**kwargs: object) -> None:
        captured.update(kwargs)

    monkeypatch.setattr("phcol.cli.load_settings", lambda: settings)
    monkeypatch.setattr("phcol.cli.storage_from_settings", lambda _settings: storage)
    monkeypatch.setattr("phcol.cli.doe_http.new_http_client", lambda: nullcontext(client))
    monkeypatch.setattr("phcol.cli.doe_pipeline.ingest", ingest_doe)

    assert main(["ingest", "--dataset", DOE_DATASET, "--month", "2026-08"]) == 0
    assert captured["month"] == "2026-08"
    assert captured["storage"] is storage


def test_doe_ingest_cli_routes_bounded_ranges_to_doe_application(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = Settings(
        database_url=SecretStr("postgresql://test:test@127.0.0.1/test"), landing_root=tmp_path
    )
    storage = object()
    client = object()
    captured: dict[str, object] = {}

    def ingest_doe_range(**kwargs: object) -> None:
        captured.update(kwargs)

    monkeypatch.setattr("phcol.cli.load_settings", lambda: settings)
    monkeypatch.setattr("phcol.cli.storage_from_settings", lambda _settings: storage)
    monkeypatch.setattr("phcol.cli.doe_http.new_http_client", lambda: nullcontext(client))
    monkeypatch.setattr("phcol.cli.doe_pipeline.ingest_range", ingest_doe_range)

    assert (
        main(
            [
                "ingest",
                "--dataset",
                DOE_DATASET,
                "--start",
                "2026-07",
                "--end",
                "2026-09",
            ]
        )
        == 0
    )
    assert captured["start_month"] == "2026-07"
    assert captured["end_month"] == "2026-09"
    assert captured["storage"] is storage


def test_doe_replay_cli_routes_without_creating_an_http_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = Settings(
        database_url=SecretStr("postgresql://test:test@127.0.0.1/test"), landing_root=tmp_path
    )
    storage = object()
    captured: dict[str, object] = {}

    def replay_doe(location: object, **kwargs: object) -> None:
        captured["location"] = location
        captured.update(kwargs)

    monkeypatch.setattr("phcol.cli.load_settings", lambda: settings)
    monkeypatch.setattr("phcol.cli.storage_for_uri", lambda _location, _settings: storage)
    monkeypatch.setattr("phcol.cli.doe_pipeline.replay", replay_doe)
    monkeypatch.setattr(
        "phcol.cli.doe_http.new_http_client", lambda: pytest.fail("DOE replay opened HTTP")
    )

    location = "file:///tmp/doe-run"
    assert main(["replay", "--dataset", DOE_DATASET, "--run-uri", location]) == 0
    assert captured["location"] == location
    assert captured["storage"] is storage


def test_migrate_landings_cli_writes_report_and_fails_for_unmigrated_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = Settings(
        database_url=SecretStr("postgresql://test:test@127.0.0.1/test"), landing_root=tmp_path
    )
    source = object()
    destination = object()
    report = tmp_path / "migration.csv"
    captured: dict[str, object] = {}

    def filesystem_storage(root: Path) -> object:
        captured["root"] = root
        return source

    def write_report(path: Path, rows: list[MigrationRecord]) -> None:
        captured["report"] = path
        captured["rows"] = rows

    monkeypatch.setattr("phcol.cli.load_settings", lambda: settings)
    monkeypatch.setattr("phcol.cli.FilesystemRawStorage", filesystem_storage)
    monkeypatch.setattr("phcol.cli.S3RawStorage.from_aws_config", lambda **kwargs: destination)
    monkeypatch.setattr("phcol.cli.discover_filesystem_runs", lambda root: ["file:///run"])
    monkeypatch.setattr(
        "phcol.cli.migrate_landing",
        lambda *_args: [MigrationRecord("file:///run", "", "", "incomplete", "no manifest")],
    )
    monkeypatch.setattr("phcol.cli.write_migration_report", write_report)

    result = main(
        [
            "migrate-landings",
            "--target-bucket",
            "phcol-raw-dev",
            "--target-region",
            "ap-southeast-1",
            "--report",
            str(report),
        ]
    )

    assert result == 1
    assert captured["root"] == tmp_path
    assert captured["report"] == report
