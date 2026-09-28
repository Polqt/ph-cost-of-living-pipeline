"""ingest(dataset, start, end): the one application entry point for scheduled runs and backfills.

extract -> land (manifest last) -> read back from disk -> validate/normalize -> one DB transaction.
Loading always reads the landed files, never in-memory responses, so the landing alone is
proven sufficient to rebuild raw on every run.
"""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import psycopg

from phcol.core.errors import InvalidRequest, PipelineError
from phcol.core.logs import log_context
from phcol.db import load
from phcol.pipeline.landing import RunLanding, read_landed, run_folder
from phcol.psa import cpi
from phcol.psa.client import Fetched, OpenStatClient

log = logging.getLogger(__name__)

SOURCE = "psa"
TABLE_PATH = f"{cpi.FOLDER}/{cpi.TABLE_FILE}"


@dataclass(frozen=True)
class RunResult:
    run_id: UUID
    status: str
    landing_folder: Path
    counts: load.LoadCounts


def ingest(
    dataset: str,
    *,
    start: str | None,
    end: str | None,
    database_url: str,
    landing_root: Path,
    http: httpx.Client,
    sleep: Callable[[float], None] = time.sleep,
) -> RunResult:
    if dataset != cpi.DATASET:
        raise InvalidRequest(f"unknown dataset {dataset!r}; known: {cpi.DATASET}")
    run_id, started = uuid4(), datetime.now(UTC)
    with log_context(run_id=str(run_id), dataset=dataset):
        log.info("run_started", extra={"start": start, "end": end})
        load.start_run(database_url, run_id, dataset, start, end)
        try:
            folder = run_folder(landing_root, SOURCE, dataset, run_id, started)
            _extract(folder, run_id, start, end, OpenStatClient(http, sleep=sleep))
            counts = load_landed_run(folder, run_id, dataset, database_url)
        except Exception as e:
            error_class = _error_class(e)
            log.exception("run_failed", extra={"error_class": error_class})
            try:
                load.fail_run(database_url, run_id, error_class, f"{type(e).__name__}: {e}")
            except Exception:
                log.exception("run_failure_not_recorded")  # row stays 'running': outcome unknown
            raise
        duration = (datetime.now(UTC) - started).total_seconds()
        log.info("run_finished", extra={"duration_s": duration})
        return RunResult(run_id, "succeeded", folder, counts)


def _error_class(e: Exception) -> str:
    if isinstance(e, PipelineError):
        return e.error_class
    if isinstance(e, psycopg.Error):
        return "database_failed"  # rerunnable: T1 rolled back
    return "internal_error"


def _extract(
    folder: Path, run_id: UUID, start: str | None, end: str | None, source: OpenStatClient
) -> None:
    landing = RunLanding.create(folder)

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
    years = _years_in_range(table.years, start, end)

    for i, plan in enumerate(cpi.plan_queries(table, years), start=1):
        landing.write(f"part-{i:04d}.request.json", "request", plan.body)
        land(f"part-{i:04d}.json", "data", source.post(TABLE_PATH, plan.body))

    landing.write_manifest(
        run_id=run_id,
        source=SOURCE,
        dataset=cpi.DATASET,
        source_table_id=cpi.SOURCE_TABLE_ID,
        requested_start=start,
        requested_end=end,
        resolved_years=[int(y) for y in years],
        requests_made=source.requests_made,
        created_at=datetime.now(UTC).isoformat(),
    )
    log.info("manifest_written", extra={"files": len(landing.files)})


def _years_in_range(available: list[str], start: str | None, end: str | None) -> list[str]:
    # Whole years (PXWeb selects Year x Period). Edge cases and validation: ticket 07.
    first = int(start[:4]) if start else None
    last = int(end[:4]) if end else None
    return [
        y
        for y in available
        if (first is None or int(y) >= first) and (last is None or int(y) <= last)
    ]


def load_landed_run(folder: Path, run_id: UUID, dataset: str, database_url: str) -> load.LoadCounts:
    """Validate and normalize a complete landed run from disk, then load it in one transaction."""
    manifest, files = read_landed(folder)
    table = cpi.resolve_metadata(files["metadata.json"])
    observations: list[cpi.Observation] = []
    for entry in manifest["files"]:
        if entry["kind"] == "data":
            request = entry["name"].removesuffix(".json") + ".request.json"
            plan = cpi.plan_from_request(files[request], table)
            observations += cpi.parse_part(files[entry["name"]], plan, table)
    log.info("validation_summary", extra={"cells": len(observations)})

    payloads = [
        load.PayloadRow(
            file_name=e["name"],
            kind=e["kind"],
            uri=(folder / e["name"]).resolve().as_uri(),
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
        landing_uri=folder.resolve().as_uri(),
        payloads=payloads,
        observations=observations,
        source_table_updated=cpi.table_updated(files["listing.json"]),
        resolved_years=manifest["resolved_years"],
        requests_made=manifest["requests_made"],
    )
    log.info("load_committed", extra=vars(counts))
    return counts
