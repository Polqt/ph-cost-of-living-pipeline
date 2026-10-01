"""Application flow for DOE NCR raw capture and offline replay."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from phcol.core.errors import ContractViolation, LandingError
from phcol.core.logs import log_context
from phcol.db import doe_capture, load
from phcol.db.payloads import PayloadRow
from phcol.doe.ncr_archive import (
    ARCHIVE_URL,
    NcrReportLink,
    reports_for_month,
    validate_doe_url,
    validate_month,
)
from phcol.doe.ncr_client import DoeFetched, DoeNcrClient
from phcol.doe.ncr_pdf import NcrParseError, NcrReport, parse_ncr_report
from phcol.pipeline.ingest import error_class_for, read_landed_logged
from phcol.pipeline.landing import RunLanding
from phcol.pipeline.storage import FilesystemRawStorage, RawStorage

log = logging.getLogger(__name__)
SOURCE = "doe"
DATASET = "doe_ncr_retail_pump_prices"


@dataclass(frozen=True)
class DoeRunResult:
    run_id: UUID
    status: str
    landing_uri: str
    reports_landed: int


def ingest(
    *,
    month: str,
    database_url: str,
    storage: RawStorage,
    http: DoeNcrClient,
    run_id: UUID | None = None,
) -> DoeRunResult:
    """Capture one month of validated official DOE NCR PDFs, without loading values."""
    start_month = validate_month(month)

    selected_run_id = run_id if run_id is not None else uuid4()
    started_at = datetime.now(UTC)
    with log_context(run_id=str(selected_run_id), dataset=DATASET):
        load.start_run(database_url, selected_run_id, DATASET, month, month)
        landing: RunLanding | None = None
        landing_verified = False
        try:
            run_uri = storage.new_run_uri(SOURCE, DATASET, selected_run_id, started_at)
            landing = RunLanding.create(storage, run_uri)
            archive = http.get(ARCHIVE_URL, expected="html")
            landing.write("archive.html", "listing", archive.body, _http_metadata(archive))
            links = reports_for_month(archive.body, month)
            reports: list[dict[str, str]] = []
            for index, link in enumerate(links, start=1):
                fetched = http.get(link.url, expected="pdf")
                name = f"report-{index:04d}.pdf"
                landing.write(name, "data", fetched.body, _http_metadata(fetched))
                report = _parse_pdf(fetched.body, link)
                reports.append(
                    {
                        "name": name,
                        "label": link.label,
                        "url": link.url,
                        "period_start": report.period_start.isoformat(),
                        "period_end": report.period_end.isoformat(),
                    }
                )
            landing.write_manifest(
                run_id=selected_run_id,
                source=SOURCE,
                dataset=DATASET,
                requested_start=month,
                requested_end=month,
                resolved_years=[start_month.year],
                report_month=month,
                reports=reports,
                requests_made=http.requests_made,
                created_at=datetime.now(UTC).isoformat(),
            )
            landing_verified = True
            log.info(
                "raw_storage_completed",
                extra={
                    "run_id": str(selected_run_id),
                    "dataset": DATASET,
                    "backend": storage.backend,
                    "stage": "landing",
                    "duration_s": landing.storage_elapsed_s,
                    "object_count": landing.object_count,
                    "bytes_written": landing.bytes_written,
                },
            )
            manifest, files = read_landed_logged(storage, run_uri, selected_run_id, dataset=DATASET)
            report_count = _validate_capture(manifest, files)
            payloads = _payload_rows(manifest, storage, run_uri)
            doe_capture.complete_capture(
                database_url,
                run_id=selected_run_id,
                dataset=DATASET,
                month=month,
                landing_uri=run_uri,
                payloads=payloads,
                requests_made=http.requests_made,
            )
        except Exception as error:
            if not landing_verified:
                _log_storage_failure(storage, selected_run_id, landing, error)
            try:
                load.fail_run(
                    database_url,
                    selected_run_id,
                    error_class_for(error),
                    f"{type(error).__name__}: {error}",
                )
            except Exception:
                log.exception("run_failure_not_recorded")
            raise
    return DoeRunResult(selected_run_id, "succeeded", run_uri, report_count)


def replay(
    location: Path | str,
    *,
    database_url: str,
    storage: RawStorage | None = None,
) -> DoeRunResult:
    """Verify and re-record a DOE landing without making any DOE HTTP request."""
    run_uri = location.resolve().as_uri() if isinstance(location, Path) else str(location)
    if not run_uri.startswith(("file://", "s3://")):
        run_uri = Path(run_uri).resolve().as_uri()
    selected_storage = storage
    if selected_storage is None:
        if urlsplit(run_uri).scheme != "file":
            raise ContractViolation("storage_configuration", "S3 replay needs configured storage")
        selected_storage = FilesystemRawStorage()
    run_id = uuid4()
    with log_context(run_id=str(run_id), dataset=DATASET):
        load.start_run(database_url, run_id, DATASET, None, None, mode="replay")
        try:
            manifest, files = read_landed_logged(selected_storage, run_uri, run_id, dataset=DATASET)
            report_count = _validate_capture(manifest, files)
            payloads = _payload_rows(manifest, selected_storage, run_uri)
            original_run_id = UUID(manifest["run_id"])
            doe_capture.complete_capture(
                database_url,
                run_id=run_id,
                dataset=DATASET,
                month=manifest["report_month"],
                landing_uri=run_uri,
                payloads=payloads,
                requests_made=manifest["requests_made"],
                replay_of_run_id=original_run_id,
            )
        except Exception as error:
            try:
                load.fail_run(
                    database_url, run_id, error_class_for(error), f"{type(error).__name__}: {error}"
                )
            except Exception:
                log.exception("run_failure_not_recorded")
            raise
    return DoeRunResult(run_id, "succeeded", run_uri, report_count)


def _validate_capture(manifest: dict[str, Any], files: dict[str, bytes]) -> int:
    if manifest.get("source") != SOURCE or manifest.get("dataset") != DATASET:
        raise LandingError("landing is not a DOE NCR raw capture")
    month = manifest.get("report_month")
    if not isinstance(month, str):
        raise LandingError("DOE manifest is missing report_month")
    month_start = validate_month(month)
    if (
        manifest.get("requested_start") != month
        or manifest.get("requested_end") != month
        or manifest.get("resolved_years") != [month_start.year]
    ):
        raise LandingError("DOE manifest range metadata does not match report_month")
    if "archive.html" not in files:
        raise LandingError("DOE landing is missing the archive listing")
    file_entries = {entry["name"]: entry for entry in manifest["files"]}
    file_kinds = {name: entry["kind"] for name, entry in file_entries.items()}
    if file_kinds.get("archive.html") != "listing":
        raise LandingError("DOE archive listing has an invalid payload kind")
    _validate_response_metadata(file_entries["archive.html"], ARCHIVE_URL)
    links = reports_for_month(files["archive.html"], month)
    report_rows = manifest.get("reports")
    if not isinstance(report_rows, list) or len(report_rows) != len(links):
        raise LandingError("DOE manifest report list does not match the archive")
    if set(files) != {
        "archive.html",
        *(f"report-{index:04d}.pdf" for index in range(1, len(links) + 1)),
    }:
        raise LandingError("DOE landing has unexpected or missing payload files")
    if any(file_kinds.get(name) != "data" for name in files if name != "archive.html"):
        raise LandingError("DOE report PDF has an invalid payload kind")
    for index, (link, row) in enumerate(zip(links, report_rows, strict=True), start=1):
        if not isinstance(row, dict):
            raise LandingError("DOE manifest has an invalid report entry")
        name = f"report-{index:04d}.pdf"
        if row.get("name") != name or row.get("url") != link.url or row.get("label") != link.label:
            raise LandingError("DOE manifest report identity does not match the archive")
        _validate_response_metadata(file_entries[name], link.url)
        report = _parse_pdf(files[name], link)
        if (
            row.get("period_start") != report.period_start.isoformat()
            or row.get("period_end") != report.period_end.isoformat()
        ):
            raise LandingError("DOE manifest report period does not match the landed PDF")
    return len(links)


def _validate_response_metadata(entry: dict[str, Any], requested_url: str) -> None:
    metadata = entry.get("http")
    if (
        not isinstance(metadata, dict)
        or metadata.get("status") != 200
        or metadata.get("requested_url") != requested_url
        or not isinstance(metadata.get("final_url"), str)
    ):
        raise LandingError(f"DOE landing has invalid HTTP metadata for {entry['name']}")
    try:
        validate_doe_url(metadata["final_url"])
    except ContractViolation as error:
        raise LandingError(
            f"DOE landing has an unapproved final URL for {entry['name']}"
        ) from error


def _payload_rows(manifest: dict[str, Any], storage: RawStorage, run_uri: str) -> list[PayloadRow]:
    rows: list[PayloadRow] = []
    for entry in manifest["files"]:
        http_metadata = entry["http"]
        rows.append(
            PayloadRow(
                file_name=entry["name"],
                kind=entry["kind"],
                uri=storage.object_uri(run_uri, entry["name"]),
                sha256=entry["sha256"],
                size_bytes=entry["size"],
                http_status=http_metadata["status"] if http_metadata else None,
                fetched_at=(
                    datetime.fromisoformat(http_metadata["fetched_at"]) if http_metadata else None
                ),
            )
        )
    return rows


def _parse_pdf(payload: bytes, link: NcrReportLink) -> NcrReport:
    try:
        report = parse_ncr_report(payload)
    except NcrParseError as error:
        raise ContractViolation("pdf_contract", str(error)) from error
    if (report.period_start, report.period_end) != (link.period_start, link.period_end):
        raise ContractViolation(
            "period_mismatch",
            f"DOE archive label {link.label!r} does not match the linked PDF report period",
        )
    return report


def _http_metadata(fetched: DoeFetched) -> dict[str, Any]:
    return {
        "status": fetched.status,
        "headers": fetched.headers,
        "fetched_at": fetched.fetched_at.isoformat(),
        "elapsed_s": fetched.elapsed_s,
        "requested_url": fetched.requested_url,
        "final_url": fetched.final_url,
    }


def _log_storage_failure(
    storage: RawStorage,
    run_id: UUID,
    landing: RunLanding | None,
    error: Exception,
) -> None:
    if not isinstance(error, LandingError):
        return
    log.error(
        "raw_storage_failed",
        extra={
            "run_id": str(run_id),
            "dataset": DATASET,
            "backend": storage.backend,
            "stage": "landing",
            "duration_s": landing.storage_elapsed_s if landing else 0,
            "object_count": landing.object_count if landing else 0,
            "bytes_written": landing.bytes_written if landing else 0,
            "error_class": error.error_class,
        },
    )
