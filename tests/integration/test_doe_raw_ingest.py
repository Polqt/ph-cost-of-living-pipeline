import json
import logging
from datetime import UTC, date, datetime
from pathlib import Path
from uuid import uuid4

import httpx
import psycopg
import pytest
from psycopg.errors import CheckViolation

from phcol.core.errors import (
    ContractViolation,
    InvalidRequest,
    LandingError,
    LandingIncomplete,
    LandingIntegrityError,
    SourceRejected,
)
from phcol.core.logs import configure_logging
from phcol.db import doe_capture, load
from phcol.db.payloads import PayloadRow
from phcol.doe import DATASET, SOURCE
from phcol.doe.ncr_archive import ARCHIVE_URL, NcrReportLink
from phcol.doe.ncr_client import DoeNcrClient
from phcol.doe.ncr_pdf import parse_ncr_report
from phcol.pipeline.doe import DoeRunResult, ingest, ingest_range, replay
from phcol.pipeline.landing import RunLanding, read_landed
from phcol.pipeline.storage import FilesystemRawStorage

FIXTURES = Path(__file__).parents[1] / "fixtures" / "doe"
MONTH = "2026-08"
REPORT_URL = "https://prod-cms.doe.gov.ph/documents/d/guest/ncr-price-monitoring-07282026-pdf"
OLDER_REPORT_URL = "https://prod-cms.doe.gov.ph/documents/d/guest/ncr-price-monitoring-12032020-pdf"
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
    report_name = manifest["reports"][0]["name"]
    assert landed[report_name] == pdf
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
            " WHERE r.dataset = %s"
            " ORDER BY CASE r.mode WHEN 'ingest' THEN 0 ELSE 1 END, p.file_name",
            (DATASET,),
        ).fetchall()
        doe_tables = conn.execute(
            "SELECT to_regclass('raw.doe_ncr_observation_version'),"
            " (SELECT count(*) FROM raw.doe_ncr_observation_version)"
        ).fetchone()

    assert runs == [
        (first.run_id, "ingest", "succeeded", None),
        (replayed.run_id, "replay", "succeeded", first.run_id),
    ]
    assert payloads == [("archive.html", "listing"), (report_name, "data")] * 2
    assert doe_tables == ("raw.doe_ncr_observation_version", 84)
    with psycopg.connect(migrated_db) as conn:
        run_observation_counts = conn.execute(
            "SELECT first_seen_run_id, last_seen_run_id, count(*)"
            " FROM raw.doe_ncr_observation_version"
            " GROUP BY first_seen_run_id, last_seen_run_id"
        ).fetchall()
    assert run_observation_counts == [(first.run_id, replayed.run_id, 84)]
    storage_events = [
        record
        for record in caplog.records
        if record.getMessage() == "raw_storage_completed"
        and record.__dict__.get("dataset") == DATASET
    ]
    assert [(record.__dict__["stage"], record.__dict__["run_id"]) for record in storage_events] == [
        ("landing", str(first.run_id)),
        ("read", str(first.run_id)),
        ("read", str(replayed.run_id)),
    ]


def test_bounded_ingest_loads_each_selected_report_without_filling_gaps(
    migrated_db: str, tmp_path: Path
) -> None:
    archive = (
        "<html><table>"
        "<tr><td><strong>2020</strong></td><td>December"
        f"<a href='{OLDER_REPORT_URL}'>December 3</a></td></tr>"
        "<tr><td><strong>2026</strong></td><td>July"
        f"<a href='{REPORT_URL}'>July 28 to August 3</a></td></tr>"
        "</table></html>"
    ).encode()
    request_urls: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        request_urls.append(str(request.url))
        if str(request.url) == ARCHIVE_URL:
            return httpx.Response(200, headers={"Content-Type": "text/html"}, content=archive)
        if str(request.url) == OLDER_REPORT_URL:
            pdf = (FIXTURES / "ncr-2020-12-03.pdf").read_bytes()
        else:
            assert str(request.url) == REPORT_URL
            pdf = (FIXTURES / "ncr-2026-07-28.pdf").read_bytes()
        return httpx.Response(200, headers={"Content-Type": "application/pdf"}, content=pdf)

    storage = FilesystemRawStorage(tmp_path)
    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        result = ingest_range(
            start_month="2020-12",
            end_month="2026-08",
            database_url=migrated_db,
            storage=storage,
            http=DoeNcrClient(http, sleep=lambda _seconds: None),
        )

    manifest, _landed = read_landed(storage, result.landing_uri)
    assert result.status == "succeeded"
    assert result.reports_landed == 2
    assert request_urls == [ARCHIVE_URL, OLDER_REPORT_URL, REPORT_URL]
    assert manifest["uncovered_periods"]
    with psycopg.connect(migrated_db) as conn:
        row = conn.execute(
            "SELECT count(*), count(DISTINCT report_period_start),"
            " min(report_period_start), max(report_period_start)"
            " FROM raw.doe_ncr_observation_version"
        ).fetchone()
    assert row == (140, 2, date(2020, 12, 3), date(2026, 7, 28))


def test_http_source_failure_fails_run_without_payload_or_observation_rows(
    migrated_db: str, tmp_path: Path
) -> None:
    requests: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(str(request.url))
        if str(request.url) == ARCHIVE_URL:
            return httpx.Response(200, headers={"Content-Type": "text/html"}, content=ARCHIVE)
        return httpx.Response(404, content=b"not found")

    storage = FilesystemRawStorage(tmp_path)
    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        client = DoeNcrClient(http, sleep=lambda _seconds: None)
        with pytest.raises(SourceRejected, match="HTTP 404"):
            ingest(month=MONTH, database_url=migrated_db, storage=storage, http=client)

    assert requests == [ARCHIVE_URL, REPORT_URL]
    with psycopg.connect(migrated_db) as conn:
        run = conn.execute(
            "SELECT status, error_class,"
            " (SELECT count(*) FROM raw.source_payload p WHERE p.run_id = r.run_id),"
            " (SELECT count(*) FROM raw.doe_ncr_observation_version)"
            " FROM raw.ingestion_run r WHERE r.dataset = %s",
            (DATASET,),
        ).fetchone()
    assert run == ("failed", "source_rejected", 0, 0)
    assert not tuple(tmp_path.rglob("manifest.json"))


@pytest.mark.parametrize(
    ("damage", "error_type", "error_class"),
    [
        ("missing", LandingIncomplete, "landing_incomplete"),
        ("corrupt", LandingIntegrityError, "landing_integrity_error"),
    ],
)
def test_replay_rejects_missing_or_corrupt_pdf_without_loading(
    migrated_db: str,
    tmp_path: Path,
    damage: str,
    error_type: type[Exception],
    error_class: str,
) -> None:
    pdf = (FIXTURES / "ncr-2026-07-28.pdf").read_bytes()

    def respond(request: httpx.Request) -> httpx.Response:
        if str(request.url) == ARCHIVE_URL:
            return httpx.Response(200, headers={"Content-Type": "text/html"}, content=ARCHIVE)
        return httpx.Response(200, headers={"Content-Type": "application/pdf"}, content=pdf)

    storage = FilesystemRawStorage(tmp_path)
    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        captured = ingest(
            month=MONTH,
            database_url=migrated_db,
            storage=storage,
            http=DoeNcrClient(http, sleep=lambda _seconds: None),
        )

    manifest, _landed = read_landed(storage, captured.landing_uri)
    report_path = Path.from_uri(captured.landing_uri) / manifest["reports"][0]["name"]
    if damage == "missing":
        report_path.unlink()
    else:
        report_path.write_bytes(b"corrupt replacement bytes")

    with pytest.raises(error_type):
        replay(captured.landing_uri, database_url=migrated_db, storage=storage)

    with psycopg.connect(migrated_db) as conn:
        run = conn.execute(
            "SELECT r.status, r.error_class,"
            " (SELECT count(*) FROM raw.source_payload p WHERE p.run_id = r.run_id),"
            " (SELECT count(*) FROM raw.doe_ncr_observation_version)"
            " FROM raw.ingestion_run r WHERE r.mode = 'replay'",
        ).fetchone()
    assert run == ("failed", error_class, 0, 84)


def test_replay_rejects_complete_landing_with_unsupported_pdf_layout(
    migrated_db: str, tmp_path: Path
) -> None:
    storage = FilesystemRawStorage(tmp_path)
    run_uri = storage.new_run_uri(SOURCE, DATASET, uuid4(), datetime.now(UTC))
    link = NcrReportLink(
        "July 28 to August 3",
        REPORT_URL,
        date(2026, 7, 28),
        date(2026, 8, 3),
    )
    landing = RunLanding.create(storage, run_uri)

    def response_metadata(url: str, content_type: str) -> dict[str, object]:
        return {
            "status": 200,
            "headers": {"content-type": content_type},
            "fetched_at": datetime.now(UTC).isoformat(),
            "elapsed_s": 0.01,
            "requested_url": url,
            "final_url": url,
        }

    landing.write(
        "archive.html",
        "listing",
        ARCHIVE,
        response_metadata(ARCHIVE_URL, "text/html"),
    )
    landing.write(
        link.object_name,
        "data",
        b"%PDF-valid-signature-but-unsupported-layout",
        response_metadata(REPORT_URL, "application/pdf"),
    )
    landing.write_manifest(
        run_id=uuid4(),
        source=SOURCE,
        dataset=DATASET,
        requested_start=MONTH,
        requested_end=MONTH,
        resolved_years=[2026],
        report_month=MONTH,
        reports=[
            {
                "name": link.object_name,
                "label": link.label,
                "url": link.url,
                "period_start": link.period_start.isoformat(),
                "period_end": link.period_end.isoformat(),
            }
        ],
        requests_made=2,
    )

    with pytest.raises(ContractViolation, match="cannot be read"):
        replay(run_uri, database_url=migrated_db, storage=storage)

    with psycopg.connect(migrated_db) as conn:
        replay_run = conn.execute(
            "SELECT status, error_class FROM raw.ingestion_run WHERE mode = 'replay'"
        ).fetchone()
        payload_count = conn.execute("SELECT count(*) FROM raw.source_payload").fetchone()
        observation_count = conn.execute(
            "SELECT count(*) FROM raw.doe_ncr_observation_version"
        ).fetchone()
    assert replay_run == ("failed", "contract_violation")
    assert payload_count == (0,)
    assert observation_count == (0,)


def test_replay_rejects_older_capture_after_newer_doe_load(
    migrated_db: str, tmp_path: Path
) -> None:
    pdf = (FIXTURES / "ncr-2026-07-28.pdf").read_bytes()

    def respond(request: httpx.Request) -> httpx.Response:
        if str(request.url) == ARCHIVE_URL:
            return httpx.Response(200, headers={"Content-Type": "text/html"}, content=ARCHIVE)
        return httpx.Response(200, headers={"Content-Type": "application/pdf"}, content=pdf)

    storage = FilesystemRawStorage(tmp_path)

    def capture() -> DoeRunResult:
        with httpx.Client(transport=httpx.MockTransport(respond)) as http:
            return ingest(
                month=MONTH,
                database_url=migrated_db,
                storage=storage,
                http=DoeNcrClient(http, sleep=lambda _seconds: None),
            )

    first = capture()
    second = capture()
    with pytest.raises(InvalidRequest, match="older than loaded data"):
        replay(first.landing_uri, database_url=migrated_db, storage=storage)

    with psycopg.connect(migrated_db) as conn:
        runs = conn.execute(
            "SELECT mode, status, error_class FROM raw.ingestion_run"
            " WHERE dataset = %s ORDER BY started_at",
            (DATASET,),
        ).fetchall()
        failed_replay_payloads = conn.execute(
            "SELECT count(*) FROM raw.source_payload p"
            " JOIN raw.ingestion_run r USING (run_id)"
            " WHERE r.dataset = %s AND r.mode = 'replay' AND r.status = 'failed'",
            (DATASET,),
        ).fetchone()
        last_seen = conn.execute(
            "SELECT count(*) FROM raw.doe_ncr_observation_version"
            " WHERE last_seen_run_id = %s AND superseded_by_run_id IS NULL",
            (second.run_id,),
        ).fetchone()
    assert runs == [
        ("ingest", "succeeded", None),
        ("ingest", "succeeded", None),
        ("replay", "failed", "invalid_request"),
    ]
    assert failed_replay_payloads == (0,)
    assert last_seen == (84,)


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
        payload_count_row = conn.execute("SELECT count(*) FROM raw.source_payload").fetchone()
    assert payload_count_row is not None
    payload_count = payload_count_row[0]

    assert run == ("failed", "contract_violation")
    assert payload_count == 0
    archive_object = next(tmp_path.rglob("archive.html"))
    assert not (archive_object.parent / "manifest.json").exists()


def test_archive_with_no_selected_report_fails_without_a_success_manifest(
    migrated_db: str, tmp_path: Path
) -> None:
    historical_only = (
        f"<html><table><tr><td><strong>2025</strong></td><td>December"
        f"<a href='{REPORT_URL}'>December 2 to 8</a></td></tr></table></html>"
    ).encode()

    def respond(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"Content-Type": "text/html"}, content=historical_only)

    storage = FilesystemRawStorage(tmp_path)
    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        client = DoeNcrClient(http, sleep=lambda _seconds: None)
        with pytest.raises(ContractViolation, match="no report overlapping"):
            ingest(month=MONTH, database_url=migrated_db, storage=storage, http=client)

    with psycopg.connect(migrated_db) as conn:
        run = conn.execute(
            "SELECT status, requested_start, requested_end FROM raw.ingestion_run"
            " WHERE dataset = %s",
            (DATASET,),
        ).fetchone()
    assert run == ("failed", MONTH, MONTH)
    assert not tuple(tmp_path.rglob("manifest.json"))


def test_archive_url_conflict_outside_requested_range_fails_capture_before_pdf_fetch(
    migrated_db: str, tmp_path: Path
) -> None:
    conflicted_archive = (
        "<html><table><tr><td><strong>2026</strong></td><td>"
        f"<a href='{REPORT_URL}'>December 31, 2025 to January 6, 2026</a>"
        f"<a href='{REPORT_URL}'>January 7 to 13</a>"
        "</td></tr></table></html>"
    ).encode()
    requests: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(str(request.url))
        assert str(request.url) == ARCHIVE_URL
        with psycopg.connect(migrated_db) as conn:
            run = conn.execute(
                "SELECT status FROM raw.ingestion_run WHERE dataset = %s",
                (DATASET,),
            ).fetchone()
        assert run == ("running",)
        return httpx.Response(
            200, headers={"Content-Type": "text/html"}, content=conflicted_archive
        )

    storage = FilesystemRawStorage(tmp_path)
    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        client = DoeNcrClient(http, sleep=lambda _seconds: None)
        with pytest.raises(ContractViolation, match="repeats a report link"):
            ingest(
                month="2025-12",
                database_url=migrated_db,
                storage=storage,
                http=client,
            )

    assert requests == [ARCHIVE_URL]
    with psycopg.connect(migrated_db) as conn:
        run_state = conn.execute(
            "SELECT r.status,"
            " (SELECT count(*) FROM raw.source_payload p WHERE p.run_id = r.run_id),"
            " (SELECT count(*) FROM raw.doe_ncr_observation_version)"
            " FROM raw.ingestion_run r WHERE r.dataset = %s",
            (DATASET,),
        ).fetchone()
    assert run_state is not None
    status, payload_count, observation_count = run_state
    assert (status, payload_count, observation_count) == ("failed", 0, 0)
    assert not tuple(tmp_path.rglob("manifest.json"))


def test_overlapping_range_backfills_keep_stable_payload_identity_and_record_hash_changes(
    migrated_db: str, tmp_path: Path
) -> None:
    pdf = (FIXTURES / "ncr-2026-07-28.pdf").read_bytes()
    responses = [pdf, pdf, pdf + b"\n% changed report bytes\n"]
    report_names: list[str] = []
    archive_requests: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        if str(request.url) == ARCHIVE_URL:
            archive_requests.append(str(request.url))
            return httpx.Response(200, headers={"Content-Type": "text/html"}, content=ARCHIVE)
        report_names.append(request.url.path.rsplit("/", maxsplit=1)[-1])
        return httpx.Response(
            200,
            headers={
                "Content-Type": "application/pdf",
                "ETag": '"report-v1"',
                "Last-Modified": "Tue, 28 Jul 2026 00:00:00 GMT",
            },
            content=responses.pop(0),
        )

    storage = FilesystemRawStorage(tmp_path)

    def capture(month: str | None = None) -> DoeRunResult:
        with httpx.Client(transport=httpx.MockTransport(respond)) as http:
            client = DoeNcrClient(http, sleep=lambda _seconds: None)
            if month is not None:
                return ingest(
                    month=month,
                    database_url=migrated_db,
                    storage=storage,
                    http=client,
                )
            return ingest_range(
                start_month="2026-07",
                end_month="2026-09",
                database_url=migrated_db,
                storage=storage,
                http=client,
            )

    first = capture("2026-08")
    second = capture()
    third = capture()

    first_manifest, first_files = read_landed(storage, first.landing_uri)
    second_manifest, second_files = read_landed(storage, second.landing_uri)
    third_manifest, third_files = read_landed(storage, third.landing_uri)
    first_name = first_manifest["reports"][0]["name"]
    assert first_name == second_manifest["reports"][0]["name"]
    assert first_name == third_manifest["reports"][0]["name"]
    assert first_files[first_name] == second_files[first_name]
    assert third_files[first_name] != second_files[first_name]
    assert second_manifest["requested_start"] == "2026-07"
    assert second_manifest["requested_end"] == "2026-09"
    assert second_manifest["uncovered_periods"] == [
        {"start": "2026-07-01", "end": "2026-07-27"},
        {"start": "2026-08-04", "end": "2026-09-30"},
    ]
    assert second_manifest["capture_metrics"]["report_bytes"] == len(pdf)
    assert second_manifest["capture_metrics"]["request_duration_s"] >= 0
    assert second_manifest["capture_metrics"]["reports_with_etag"] == 1
    assert second_manifest["capture_metrics"]["reports_with_last_modified"] == 1
    assert len(archive_requests) == 3
    assert len(report_names) == 3
    assert len(set(report_names)) == 1

    with psycopg.connect(migrated_db) as conn:
        versions = []
        for result in (first, second, third):
            version = conn.execute(
                "SELECT file_name, sha256 FROM raw.source_payload"
                " WHERE run_id = %s AND kind = 'data'",
                (result.run_id,),
            ).fetchone()
            assert version is not None
            versions.append(version)
        version_state = conn.execute(
            "SELECT count(*), count(*) FILTER (WHERE superseded_by_run_id IS NULL),"
            " count(*) FILTER (WHERE last_seen_run_id = %s)"
            " FROM raw.doe_ncr_observation_version",
            (third.run_id,),
        ).fetchone()
        assert version_state is not None

    assert [filename for filename, _sha in versions] == [first_name] * 3
    assert versions[0][1] == versions[1][1]
    assert versions[2][1] != versions[1][1]
    assert version_state == (84, 84, 84)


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
            start_month=MONTH,
            end_month=MONTH,
            resolved_years=[2026],
            landing_uri="file:///raw/run",
            payloads=[payload],
            requests_made=-1,
            reports=(parse_ncr_report((FIXTURES / "ncr-2026-07-28.pdf").read_bytes()),),
        )

    with psycopg.connect(migrated_db) as conn:
        payload_count_row = conn.execute(
            "SELECT count(*) FROM raw.source_payload WHERE run_id = %s", (run_id,)
        ).fetchone()
        observation_count_row = conn.execute(
            "SELECT count(*) FROM raw.doe_ncr_observation_version"
        ).fetchone()
        run_status_row = conn.execute(
            "SELECT status FROM raw.ingestion_run WHERE run_id = %s", (run_id,)
        ).fetchone()

    assert payload_count_row is not None
    assert observation_count_row is not None
    assert run_status_row is not None
    payload_count = payload_count_row[0]
    observation_count = observation_count_row[0]
    run_status = run_status_row[0]

    assert payload_count == 0
    assert observation_count == 0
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
