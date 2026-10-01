"""Transactional run and payload metadata writes for DOE raw-only captures."""

from collections.abc import Sequence
from uuid import UUID

from phcol.core.errors import PipelineError
from phcol.db.connection import connect
from phcol.db.payloads import PayloadRow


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
    requests_made: int,
    replay_of_run_id: UUID | None = None,
) -> None:
    """Atomically record raw payload references and mark a validated capture successful."""
    if not payloads:
        raise ValueError("a successful DOE capture must reference at least one payload")
    mode = "replay" if replay_of_run_id is not None else "ingest"
    with connect(database_url) as conn, conn.transaction():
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
