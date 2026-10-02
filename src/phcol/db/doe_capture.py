"""Transactional run, payload, and DOE observation writes for validated captures."""

from collections.abc import Sequence
from typing import Any
from uuid import UUID

import psycopg

from phcol.core.errors import InvalidRequest, PipelineError
from phcol.db.connection import connect
from phcol.db.doe_load import DoeLoadCounts, write_observations
from phcol.db.payloads import PayloadRow
from phcol.doe.ncr_pdf import NcrReport


def complete_capture(
    database_url: str,
    *,
    run_id: UUID,
    dataset: str,
    start_month: str,
    end_month: str,
    resolved_years: Sequence[int],
    landing_uri: str,
    payloads: Sequence[PayloadRow],
    reports: Sequence[NcrReport],
    requests_made: int,
    replay_of_run_id: UUID | None = None,
) -> DoeLoadCounts:
    """Atomically write payloads and observations, then mark the capture successful."""
    if not payloads:
        raise ValueError("a successful DOE capture must reference at least one payload")
    mode = "replay" if replay_of_run_id is not None else "ingest"
    with connect(database_url) as conn, conn.transaction():
        if replay_of_run_id is not None:
            conn.execute("SELECT pg_advisory_xact_lock(hashtext('doe.ncr_retail_pump_prices'))")
            _refuse_rewind(conn, dataset, payloads)
        with conn.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO raw.source_payload"
                " (run_id, file_name, kind, uri, sha256, size_bytes, http_status, fetched_at)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                [
                    (
                        run_id,
                        payload.file_name,
                        payload.kind,
                        payload.uri,
                        payload.sha256,
                        payload.size_bytes,
                        payload.http_status,
                        payload.fetched_at,
                    )
                    for payload in payloads
                ],
            )
        counts = write_observations(conn, run_id=run_id, reports=reports)
        marked = conn.execute(
            "UPDATE raw.ingestion_run SET status = 'succeeded', finished_at = now(),"
            " replay_of_run_id = %s, requested_start = %s, requested_end = %s,"
            " resolved_years = %s, landing_uri = %s, requests_made = %s"
            " WHERE run_id = %s AND dataset = %s AND mode = %s AND status = 'running'",
            (
                replay_of_run_id,
                start_month,
                end_month,
                list(resolved_years),
                landing_uri,
                requests_made,
                run_id,
                dataset,
                mode,
            ),
        )
        if marked.rowcount != 1:
            raise PipelineError(f"run {run_id} is not a running DOE {mode} run")
    return counts


def _refuse_rewind(
    conn: psycopg.Connection[Any], dataset: str, payloads: Sequence[PayloadRow]
) -> None:
    fetched = [payload.fetched_at for payload in payloads if payload.fetched_at is not None]
    if not fetched:
        return
    row = conn.execute(
        "SELECT max(p.fetched_at) FROM raw.source_payload AS p"
        " JOIN raw.ingestion_run AS r USING (run_id)"
        " WHERE r.dataset = %s AND r.status = 'succeeded'",
        (dataset,),
    ).fetchone()
    newest = row[0] if row else None
    landing_fetched = max(fetched)
    if newest is not None and newest > landing_fetched:
        raise InvalidRequest(
            f"DOE landing fetched {landing_fetched.isoformat()} is older than loaded data fetched"
            f" {newest.isoformat()}; replaying it would rewind newer observations"
        )
