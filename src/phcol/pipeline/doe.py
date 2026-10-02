"""Application flow for DOE NCR raw capture and offline replay."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from phcol.core.errors import ContractViolation, InvalidRequest, LandingError
from phcol.core.logs import log_context
from phcol.db import doe_capture, load
from phcol.db.payloads import PayloadRow
from phcol.doe import DATASET, SOURCE
from phcol.doe.ncr_archive import (
    ARCHIVE_URL,
    NcrReportLink,
    reports_for_range,
    uncovered_periods,
    validate_doe_url,
    validate_month_range,
)
from phcol.doe.ncr_client import DoeFetched, DoeNcrClient
from phcol.doe.ncr_pdf import NcrParseError, NcrReport, parse_ncr_report
from phcol.pipeline.ingest import error_class_for, read_landed_logged
from phcol.pipeline.landing import RunLanding
from phcol.pipeline.storage import FilesystemRawStorage, RawStorage

log = logging.getLogger(__name__)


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
    """Capture and load validated official DOE NCR reports for one month."""
    return ingest_range(
        start_month=month,
        end_month=month,
        database_url=database_url,
        storage=storage,
        http=http,
        run_id=run_id,
    )


def ingest_range(
    *,
    start_month: str,
    end_month: str,
    database_url: str,
    storage: RawStorage,
    http: DoeNcrClient,
    run_id: UUID | None = None,
) -> DoeRunResult:
    """Capture and load all official NCR reports overlapping inclusive month bounds."""
    range_start, range_end = validate_month_range(start_month, end_month)
    resolved_years = list(range(range_start.year, range_end.year + 1))

    selected_run_id = run_id if run_id is not None else uuid4()
    started_at = datetime.now(UTC)
    with log_context(run_id=str(selected_run_id), dataset=DATASET):
        load.start_run(database_url, selected_run_id, DATASET, start_month, end_month)
        landing: RunLanding | None = None
        landing_verified = False
        try:
            run_uri = storage.new_run_uri(SOURCE, DATASET, selected_run_id, started_at)
            landing = RunLanding.create(storage, run_uri)
            archive = http.get(ARCHIVE_URL, expected="html")
            landing.write("archive.html", "listing", archive.body, _http_metadata(archive))
            links = reports_for_range(archive.body, start_month, end_month)
            reports: list[dict[str, str]] = []
            for link in links:
                fetched = http.get(link.url, expected="pdf")
                name = link.object_name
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
            report_names = [row["name"] for row in reports]
            capture_metrics = _capture_metrics(
                [
                    {"name": item.name, "size": item.size, "http": item.http}
                    for item in landing.files
                ],
                report_names,
            )
            landing.write_manifest(
                run_id=selected_run_id,
                source=SOURCE,
                dataset=DATASET,
                requested_start=start_month,
                requested_end=end_month,
                resolved_years=resolved_years,
                report_month=start_month if start_month == end_month else None,
                uncovered_periods=[
                    {"start": first.isoformat(), "end": last.isoformat()}
                    for first, last in uncovered_periods(start_month, end_month, links)
                ],
                reports=reports,
                capture_metrics=capture_metrics,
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
            parsed_reports = _validate_capture(manifest, files)
            report_count = len(parsed_reports)
            payloads = _payload_rows(manifest, storage, run_uri)
            log.info(
                "doe_capture_summary",
                extra={
                    "run_id": str(selected_run_id),
                    "dataset": DATASET,
                    "requested_start": start_month,
                    "requested_end": end_month,
                    "reports_landed": report_count,
                    "uncovered_periods": len(manifest.get("uncovered_periods", [])),
                    **capture_metrics,
                },
            )
            load_counts = doe_capture.complete_capture(
                database_url,
                run_id=selected_run_id,
                dataset=DATASET,
                start_month=start_month,
                end_month=end_month,
                resolved_years=resolved_years,
                landing_uri=run_uri,
                payloads=payloads,
                reports=parsed_reports,
                requests_made=http.requests_made,
            )
            log.info(
                "doe_observations_loaded",
                extra={
                    "run_id": str(selected_run_id),
                    "dataset": DATASET,
                    "observations_received": load_counts.observations_received,
                    "versions_inserted": load_counts.versions_inserted,
                    "versions_superseded": load_counts.versions_superseded,
                    "observations_unchanged": load_counts.observations_unchanged,
                },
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
            parsed_reports = _validate_capture(manifest, files)
            report_count = len(parsed_reports)
            payloads = _payload_rows(manifest, selected_storage, run_uri)
            original_run_id = UUID(manifest["run_id"])
            start_month = manifest["requested_start"]
            end_month = manifest["requested_end"]
            resolved_years = manifest["resolved_years"]
            load_counts = doe_capture.complete_capture(
                database_url,
                run_id=run_id,
                dataset=DATASET,
                start_month=start_month,
                end_month=end_month,
                resolved_years=resolved_years,
                landing_uri=run_uri,
                payloads=payloads,
                reports=parsed_reports,
                requests_made=manifest["requests_made"],
                replay_of_run_id=original_run_id,
            )
            log.info(
                "doe_observations_loaded",
                extra={
                    "run_id": str(run_id),
                    "dataset": DATASET,
                    "observations_received": load_counts.observations_received,
                    "versions_inserted": load_counts.versions_inserted,
                    "versions_superseded": load_counts.versions_superseded,
                    "observations_unchanged": load_counts.observations_unchanged,
                },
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


def _validate_capture(manifest: dict[str, Any], files: dict[str, bytes]) -> tuple[NcrReport, ...]:
    if manifest.get("source") != SOURCE or manifest.get("dataset") != DATASET:
        raise LandingError("landing is not a DOE NCR raw capture")
    start_month = manifest.get("requested_start")
    end_month = manifest.get("requested_end")
    if not isinstance(start_month, str) or not isinstance(end_month, str):
        raise LandingError("DOE manifest is missing requested month bounds")
    try:
        range_start, range_end = validate_month_range(start_month, end_month)
    except InvalidRequest as error:
        raise LandingError("DOE manifest has invalid requested month bounds") from error
    resolved_years = list(range(range_start.year, range_end.year + 1))
    if manifest.get("resolved_years") != resolved_years or (
        "report_month" in manifest
        and manifest.get("report_month") != (start_month if start_month == end_month else None)
    ):
        raise LandingError("DOE manifest range metadata is inconsistent")
    if "archive.html" not in files:
        raise LandingError("DOE landing is missing the archive listing")
    file_entries = {entry["name"]: entry for entry in manifest["files"]}
    file_kinds = {name: entry["kind"] for name, entry in file_entries.items()}
    if file_kinds.get("archive.html") != "listing":
        raise LandingError("DOE archive listing has an invalid payload kind")
    _validate_response_metadata(file_entries["archive.html"], ARCHIVE_URL)
    links = reports_for_range(files["archive.html"], start_month, end_month)
    report_rows = manifest.get("reports")
    if not isinstance(report_rows, list) or len(report_rows) != len(links):
        raise LandingError("DOE manifest report list does not match the archive")
    if any(file_kinds.get(name) != "data" for name in files if name != "archive.html"):
        raise LandingError("DOE report PDF has an invalid payload kind")
    expected_files = {"archive.html"}
    report_names: list[str] = []
    reports: list[NcrReport] = []
    for index, (link, row) in enumerate(zip(links, report_rows, strict=True), start=1):
        if not isinstance(row, dict):
            raise LandingError("DOE manifest has an invalid report entry")
        name = row.get("name")
        if not isinstance(name, str) or name not in {
            link.object_name,
            f"report-{index:04d}.pdf",
        }:
            raise LandingError("DOE manifest report filename does not match its archive URL")
        if row.get("url") != link.url or row.get("label") != link.label:
            raise LandingError("DOE manifest report identity does not match the archive")
        if name not in files or name not in file_entries:
            raise LandingError(f"DOE landing is missing report payload {name}")
        expected_files.add(name)
        report_names.append(name)
        _validate_response_metadata(file_entries[name], link.url)
        report = _parse_pdf(files[name], link)
        reports.append(report)
        if (
            row.get("period_start") != report.period_start.isoformat()
            or row.get("period_end") != report.period_end.isoformat()
        ):
            raise LandingError("DOE manifest report period does not match the landed PDF")
    if set(files) != expected_files:
        raise LandingError("DOE landing has unexpected or missing payload files")
    expected_gaps = [
        {"start": first.isoformat(), "end": last.isoformat()}
        for first, last in uncovered_periods(start_month, end_month, links)
    ]
    if "uncovered_periods" in manifest and manifest["uncovered_periods"] != expected_gaps:
        raise LandingError("DOE manifest uncovered periods do not match the archive")
    metrics = manifest.get("capture_metrics")
    if metrics is not None and metrics != _capture_metrics(manifest["files"], report_names):
        raise LandingError("DOE manifest capture metrics do not match landed reports")
    return tuple(reports)


def _capture_metrics(
    file_entries: list[dict[str, Any]], report_names: list[str]
) -> dict[str, int | float]:
    entries = {entry["name"]: entry for entry in file_entries}
    reports = [entries[name] for name in report_names]
    request_duration_s = sum(
        entry["http"]["elapsed_s"]
        for entry in file_entries
        if isinstance(entry.get("http"), dict)
        and isinstance(entry["http"].get("elapsed_s"), (int, float))
    )
    return {
        "report_bytes": sum(entry["size"] for entry in reports),
        "request_duration_s": round(request_duration_s, 3),
        "reports_with_etag": sum("etag" in entry["http"].get("headers", {}) for entry in reports),
        "reports_with_last_modified": sum(
            "last-modified" in entry["http"].get("headers", {}) for entry in reports
        ),
    }


def _validate_response_metadata(entry: dict[str, Any], requested_url: str) -> None:
    metadata = entry.get("http")
    if (
        not isinstance(metadata, dict)
        or metadata.get("status") != 200
        or metadata.get("requested_url") != requested_url
        or not isinstance(metadata.get("final_url"), str)
        or not isinstance(metadata.get("headers"), dict)
        or not isinstance(metadata.get("elapsed_s"), (int, float))
        or isinstance(metadata.get("elapsed_s"), bool)
        or metadata["elapsed_s"] < 0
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
