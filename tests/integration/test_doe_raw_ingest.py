import json
import logging
from pathlib import Path
from uuid import uuid4

import httpx
import psycopg
import pytest
from psycopg.errors import CheckViolation

from phcol.core.errors import ContractViolation, LandingError
from phcol.core.logs import configure_logging
from phcol.db import doe_capture, load
from phcol.db.payloads import PayloadRow
from phcol.doe.ncr_archive import ARCHIVE_URL
from phcol.doe.ncr_client import DoeNcrClient
from phcol.pipeline.doe import DATASET, ingest, replay
from phcol.pipeline.landing import read_landed
from phcol.pipeline.storage import FilesystemRawStorage

FIXTURES = Path(__file__).parents[1] / "fixtures" / "doe"
MONTH = "2026-08"
REPORT_URL = "https://prod-cms.doe.gov.ph/documents/d/guest/ncr-price-monitoring-07282026-pdf"
ARCHIVE = (
    f"<html><table><tr><td><strong>2026</strong></td><td>August"
    f"<a href='{REPORT_URL}'>July 28 to August 3</a></td></tr></table></html>"
).encode()


def test_ingest_lands_report_bytes_and_replay_uses_no_http(
    migrated_db: str, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    requests: list[str] = []
    pdf = (FIXTURES / "ncr-2026-07-28.pdf").read_bytes()

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(str(request.url))
        if str(request.url) == ARCHIVE_URL:
            with psycopg.connect(migrated_db) as conn:
                run = conn.execute(
                    "SELECT status FROM raw.ingestion_run WHERE dataset = %s",
                    (DATASET,),
                ).fetchone()
            assert run == ("running",)
            return httpx.Response(200, headers={"Content-Type": "text/html"}, content=ARCHIVE)
        assert str(request.url) == REPORT_URL
        return httpx.Response(200, headers={"Content-Type": "application/pdf"}, content=pdf)

    storage = FilesystemRawStorage(tmp_path)
    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        client = DoeNcrClient(http, sleep=lambda _seconds: None)
        first = ingest(
            month=MONTH,
            database_url=migrated_db,
            storage=storage,
            http=client,
        )

    assert first.status == "succeeded"
    assert first.reports_landed == 1
    manifest, landed = read_landed(storage, first.landing_uri)
    assert landed["archive.html"] == ARCHIVE
    assert landed["report-0001.pdf"] == pdf
    assert manifest["reports"][0]["url"] == REPORT_URL
    assert manifest["reports"][0]["period_start"] == "2026-07-28"
    assert requests == [ARCHIVE_URL, REPORT_URL]

    replayed = replay(first.landing_uri, database_url=migrated_db, storage=storage)

    assert replayed.status == "succeeded"
    assert replayed.reports_landed == 1
    assert requests == [ARCHIVE_URL, REPORT_URL]
    with psycopg.connect(migrated_db) as conn:
        runs = conn.execute(
            "SELECT run_id, mode, status, replay_of_run_id FROM raw.ingestion_run"
            " WHERE dataset = %s ORDER BY CASE mode WHEN 'ingest' THEN 0 ELSE 1 END",
            (DATASET,),
        ).fetchall()
        payloads = conn.execute(
            "SELECT p.file_name, p.kind FROM raw.source_payload AS p"
            " JOIN raw.ingestion_run AS r USING (run_id)"
            " WHERE r.dataset = %s ORDER BY r.started_at, p.file_name",
            (DATASET,),
        ).fetchall()
        doe_tables = conn.execute(
            "SELECT to_regclass('raw.doe_ncr_observation_version')"
        ).fetchone()

    assert runs == [
        (first.run_id, "ingest", "succeeded", None),
        (replayed.run_id, "replay", "succeeded", first.run_id),
    ]
    assert payloads == [("archive.html", "listing"), ("report-0001.pdf", "data")] * 2
    assert doe_tables == (None,)
    storage_events = [
        record
        for record in caplog.records
        if record.getMessage() == "raw_storage_completed" and record.dataset == DATASET
    ]
    assert [(record.stage, record.run_id) for record in storage_events] == [
        ("landing", str(first.run_id)),
        ("read", str(first.run_id)),
        ("read", str(replayed.run_id)),
    ]


def test_failed_pdf_validation_keeps_failed_run_without_payload_rows(
    migrated_db: str, tmp_path: Path
) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        if str(request.url) == ARCHIVE_URL:
            return httpx.Response(200, headers={"Content-Type": "text/html"}, content=ARCHIVE)
        return httpx.Response(
            200, headers={"Content-Type": "application/pdf"}, content=b"%PDF-broken"
        )

    storage = FilesystemRawStorage(tmp_path)
    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        client = DoeNcrClient(http, sleep=lambda _seconds: None)
        with pytest.raises(ContractViolation, match="cannot be read"):
            ingest(month=MONTH, database_url=migrated_db, storage=storage, http=client)

    with psycopg.connect(migrated_db) as conn:
        run = conn.execute(
            "SELECT status, error_class FROM raw.ingestion_run WHERE dataset = %s",
            (DATASET,),
        ).fetchone()
        payload_count = conn.execute("SELECT count(*) FROM raw.source_payload").fetchone()[0]

    assert run == ("failed", "contract_violation")
    assert payload_count == 0
    archive_object = next(tmp_path.rglob("archive.html"))
    assert not (archive_object.parent / "manifest.json").exists()


def test_payload_metadata_and_success_state_roll_back_together_on_database_error(
    migrated_db: str,
) -> None:
    run_id = uuid4()
    load.start_run(migrated_db, run_id, DATASET, MONTH, MONTH)
    payload = PayloadRow(
        file_name="archive.html",
        kind="listing",
        uri="file:///raw/archive.html",
        sha256="0" * 64,
        size_bytes=10,
        http_status=200,
        fetched_at=None,
    )

    with pytest.raises(CheckViolation):
        doe_capture.complete_capture(
            migrated_db,
            run_id=run_id,
            dataset=DATASET,
            month=MONTH,
            landing_uri="file:///raw/run",
            payloads=[payload],
            requests_made=-1,
        )

    with psycopg.connect(migrated_db) as conn:
        payload_count = conn.execute(
            "SELECT count(*) FROM raw.source_payload WHERE run_id = %s", (run_id,)
        ).fetchone()[0]
        run_status = conn.execute(
            "SELECT status FROM raw.ingestion_run WHERE run_id = %s", (run_id,)
        ).fetchone()[0]

    assert payload_count == 0
    assert run_status == "running"


def test_replay_failure_log_has_run_context_when_failure_update_fails(
    migrated_db: str,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    configure_logging()

    def fail_run(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("test database failure")

    monkeypatch.setattr(load, "fail_run", fail_run)
    with pytest.raises(LandingError, match="no manifest"):
        replay(
            tmp_path / "missing-run",
            database_url=migrated_db,
            storage=FilesystemRawStorage(tmp_path),
        )

    events = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    (record,) = [event for event in events if event["event"] == "run_failure_not_recorded"]
    assert record["run_id"]
    assert record["dataset"] == DATASET
