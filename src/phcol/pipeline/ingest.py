import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import httpx
import psycopg

from phcol.core.errors import InvalidRequest, LandingError, PipelineError
from phcol.core.logs import log_context
from phcol.db import load
from phcol.db.payloads import PayloadRow
from phcol.pipeline.landing import RunLanding, read_landed
from phcol.pipeline.storage import FilesystemRawStorage, RawStorage
from phcol.psa import cpi
from phcol.psa.client import Fetched, OpenStatClient

log = logging.getLogger(__name__)

SOURCE = "psa"
TABLE_PATH = f"{cpi.FOLDER}/{cpi.TABLE_FILE}"


@dataclass(frozen=True)
class RunResult:
    run_id: UUID
    status: str
    landing_uri: str
    counts: load.LoadCounts

    @property
    def landing_folder(self) -> Path:
        """Backwards-compatible filesystem result for existing callers and runbooks."""
        if urlsplit(self.landing_uri).scheme != "file":
            raise ValueError("landing_folder is available only for filesystem landings")
        return Path.from_uri(self.landing_uri)


def ingest(
    dataset: str,
    *,
    start: str | None,
    end: str | None,
    database_url: str,
    landing_root: Path,
    http: httpx.Client,
    storage: RawStorage | None = None,
    run_id: UUID | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> RunResult:
    if dataset != cpi.DATASET:
        raise InvalidRequest(f"unknown dataset {dataset!r}; known: {cpi.DATASET}")
    cpi.validate_range(start, end)
    run_id = run_id if run_id is not None else uuid4()
    started = datetime.now(UTC)
    selected_storage = storage if storage is not None else FilesystemRawStorage(landing_root)
    with log_context(run_id=str(run_id), dataset=dataset):
        log.info("run_started", extra={"start": start, "end": end})
        load.start_run(database_url, run_id, dataset, start, end)
        try:
            run_uri = selected_storage.new_run_uri(SOURCE, dataset, run_id, started)
            _extract(
                selected_storage,
                run_uri,
                run_id,
                start,
                end,
                OpenStatClient(http, sleep=sleep),
            )
            counts = load_landed_run(selected_storage, run_uri, run_id, dataset, database_url)
        except Exception as e:
            error_class = error_class_for(e)
            log.exception("run_failed", extra={"error_class": error_class})
            try:
                load.fail_run(database_url, run_id, error_class, f"{type(e).__name__}: {e}")
            except Exception:
                log.exception("run_failure_not_recorded")  # row stays 'running': outcome unknown
            raise
        duration = (datetime.now(UTC) - started).total_seconds()
        log.info("run_finished", extra={"duration_s": duration})
        return RunResult(run_id, "succeeded", run_uri, counts)


def error_class_for(e: Exception) -> str:
    if isinstance(e, PipelineError):
        return e.error_class
    if isinstance(e, psycopg.Error):
        return "database_failed"  # rerunnable: T1 rolled back
    return "internal_error"


def _extract(
    storage: RawStorage,
    run_uri: str,
    run_id: UUID,
    start: str | None,
    end: str | None,
    source: OpenStatClient,
) -> None:
    started = time.perf_counter()
    landing: RunLanding | None = None
    try:
        landing = RunLanding.create(storage, run_uri)

        def land(name: str, kind: str, fetched: Fetched) -> None:
            http = {
                "status": fetched.status,
                "headers": fetched.headers,
                "fetched_at": fetched.fetched_at.isoformat(),
                "elapsed_s": fetched.elapsed_s,
            }
            landing.write(name, kind, fetched.body, http)

        land("listing.json", "listing", source.get(cpi.FOLDER))
        metadata = source.get(TABLE_PATH)
        land("metadata.json", "metadata", metadata)
        table = cpi.resolve_metadata(metadata.body)
        for warning in table.warnings:
            log.warning("contract_warning", extra={"detail": warning})
        years = cpi.years_in_scope(table.years, start, end)
        log.info(
            "range_resolved", extra={"requested_start": start, "requested_end": end, "years": years}
        )

        for i, plan in enumerate(cpi.plan_queries(table, years), start=1):
            landing.write(f"part-{i:04d}.request.json", "request", plan.body)
            land(f"part-{i:04d}.json", "data", source.post(TABLE_PATH, plan.body))

        landing.write_manifest(
            run_id=run_id,
            source=SOURCE,
            dataset=cpi.DATASET,
            source_table_id=cpi.SOURCE_TABLE_ID,
            contract_version=cpi.CONTRACT_VERSION,
            requested_start=start,
            requested_end=end,
            resolved_years=[int(y) for y in years],
            requests_made=source.requests_made,
            created_at=datetime.now(UTC).isoformat(),
        )
    except LandingError as e:
        log.error(
            "raw_storage_failed",
            extra={
                "run_id": str(run_id),
                "dataset": cpi.DATASET,
                "backend": storage.backend,
                "stage": "landing",
                "duration_s": (
                    landing.storage_elapsed_s
                    if landing is not None
                    else time.perf_counter() - started
                ),
                "object_count": landing.object_count if landing is not None else 0,
                "bytes_written": landing.bytes_written if landing is not None else 0,
                "error_class": e.error_class,
            },
        )
        raise
    assert landing is not None
    log.info(
        "raw_storage_completed",
        extra={
            "run_id": str(run_id),
            "dataset": cpi.DATASET,
            "backend": storage.backend,
            "stage": "landing",
            "duration_s": landing.storage_elapsed_s,
            "object_count": landing.object_count,
            "bytes_written": landing.bytes_written,
        },
    )
    log.info("manifest_written", extra={"files": len(landing.files)})


def read_landed_logged(
    storage: RawStorage, run_uri: str, run_id: UUID, *, dataset: str = cpi.DATASET
) -> tuple[dict[str, Any], dict[str, bytes]]:
    fields: dict[str, Any] = {
        "run_id": str(run_id),
        "dataset": dataset,
        "backend": storage.backend,
        "stage": "read",
    }
    started = time.perf_counter()
    try:
        manifest, files = read_landed(storage, run_uri)
    except LandingError as e:
        duration = time.perf_counter() - started
        log.error(
            "raw_storage_failed",
            extra={**fields, "duration_s": duration, "error_class": e.error_class},
        )
        raise
    log.info(
        "raw_storage_completed",
        extra={
            **fields,
            "duration_s": time.perf_counter() - started,
            "object_count": len(files) + 1,  # Includes manifest.json.
            "payload_bytes_read": sum(map(len, files.values())),  # Excludes manifest.json.
        },
    )
    return manifest, files


def load_landed_run(
    storage: RawStorage,
    run_uri: str,
    run_id: UUID,
    dataset: str,
    database_url: str,
    *,
    replay: bool = False,
    landed: tuple[dict[str, Any], dict[str, bytes]] | None = None,
) -> load.LoadCounts:
    """Validate and normalize a complete landed run, then load it in one transaction."""
    manifest, files = landed or read_landed_logged(storage, run_uri, run_id)
    entries = manifest["files"]
    names = {entry["name"] for entry in entries}
    if len(names) != len(entries):
        raise LandingError("landing manifest contains duplicate filenames")
    if not {"listing.json", "metadata.json"}.issubset(names):
        raise LandingError("landing manifest is missing listing.json or metadata.json")
    data_entries = [entry for entry in entries if entry["kind"] == "data"]
    expected_requests = {e["name"].removesuffix(".json") + ".request.json" for e in data_entries}
    landed_requests = {e["name"] for e in entries if e["kind"] == "request"}
    if not data_entries or landed_requests != expected_requests:
        raise LandingError("landing manifest has incomplete data/request pairs")
    table = cpi.resolve_metadata(files["metadata.json"])
    try:
        resolved_years = cpi.years_in_scope(
            table.years, manifest["requested_start"], manifest["requested_end"]
        )
        stored_years = [int(year) for year in manifest["resolved_years"]]
    except (InvalidRequest, KeyError, TypeError, ValueError) as e:
        raise LandingError(f"landing manifest has invalid range metadata: {e}") from e
    if stored_years != [int(year) for year in resolved_years]:
        raise LandingError("landing manifest resolved years do not match its requested range")
    expected_cells = set().union(*(p.cells for p in cpi.plan_queries(table, resolved_years)))
    landed_cells: set[cpi.Cell] = set()
    planned_cell_count = 0
    observations: list[cpi.Observation] = []
    quarantine_rows: list[tuple[str, str, str, dict[str, object], cpi.Cell | None]] = []
    cells_received = 0
    for entry in data_entries:
        request = entry["name"].removesuffix(".json") + ".request.json"
        plan = cpi.plan_from_request(files[request], table)
        planned_cell_count += len(plan.cells)
        landed_cells.update(plan.cells)
        cells_received += len(plan.cells)
        part_quarantine: list[cpi.QuarantinedCell] = []
        observations += cpi.parse_part(
            files[entry["name"]], plan, table, part_quarantine, entry["name"]
        )
        quarantine_rows.extend(
            (entry["name"], q.rule, q.reason, q.record, q.cell) for q in part_quarantine
        )
    if landed_cells != expected_cells or planned_cell_count != len(expected_cells):
        raise LandingError("landing data parts do not cover the complete requested year range")
    log.info("validation_summary", extra={"cells": len(observations)})

    payloads = [
        PayloadRow(
            file_name=e["name"],
            kind=e["kind"],
            uri=storage.object_uri(run_uri, e["name"]),
            sha256=e["sha256"],
            size_bytes=e["size"],
            http_status=e["http"]["status"] if e["http"] else None,
            fetched_at=datetime.fromisoformat(e["http"]["fetched_at"]) if e["http"] else None,
        )
        for e in manifest["files"]
    ]
    counts = load.load_snapshot(
        database_url,
        run_id=run_id,
        dataset=dataset,
        landing_uri=run_uri,
        payloads=payloads,
        observations=observations,
        quarantined=quarantine_rows,
        cells_received=cells_received,
        source_table_updated=cpi.table_updated(files["listing.json"]),
        resolved_years=manifest["resolved_years"],
        requests_made=manifest["requests_made"],
        replay=replay,
    )
    log.info("load_committed", extra=vars(counts))
    return counts


def replay(
    location: Path | str, *, database_url: str, storage: RawStorage | None = None
) -> RunResult:
    """Rebuild raw from a complete landing; replay is for rebuilding, not rewinding."""
    dataset = cpi.DATASET
    run_id = uuid4()
    if isinstance(location, Path):
        run_uri = location.resolve().as_uri()
    elif location.startswith(("file://", "s3://")):
        run_uri = location
    else:
        run_uri = Path(location).resolve().as_uri()
    selected_storage = storage
    if selected_storage is None:
        if urlsplit(run_uri).scheme != "file":
            raise InvalidRequest("S3 replay requires an explicitly configured storage client")
        selected_storage = FilesystemRawStorage()
    with log_context(run_id=str(run_id), dataset=dataset):
        load.start_run(database_url, run_id, dataset, None, None, mode="replay")
        try:
            landed = read_landed_logged(selected_storage, run_uri, run_id)
            manifest = landed[0]
            if manifest.get("dataset") != dataset:
                raise InvalidRequest(f"unknown dataset in landing {manifest.get('dataset')!r}")
            load.set_replay_source(database_url, run_id, UUID(manifest["run_id"]))
            counts = load_landed_run(
                selected_storage, run_uri, run_id, dataset, database_url, replay=True, landed=landed
            )
        except Exception as e:
            try:
                load.fail_run(database_url, run_id, error_class_for(e), f"{type(e).__name__}: {e}")
            except Exception:
                log.exception("run_failure_not_recorded")
            raise
    return RunResult(run_id, "succeeded", run_uri, counts)
