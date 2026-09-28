"""Raw-layer writes. Transaction boundaries (spec "Transaction boundaries"):

T0 start_run     autocommit, before any network call: crashed runs stay visible as 'running'.
T1 load_snapshot one transaction for the whole database effect of a run.
T2 fail_run      separate connection after T1 rolled back (or never started).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from phcol.core.errors import PipelineError
from phcol.db.connection import connect
from phcol.psa.cpi import Observation

KEY = ("source_table_id", "geography_name", "commodity_code", "ref_year", "ref_period")
KEY_MATCH = " AND ".join(f"v.{k} = s.{k}" for k in KEY)
SAME_VALUE = "v.value_status = s.value_status AND v.value IS NOT DISTINCT FROM s.value"
CURRENT = "v.superseded_by_run_id IS NULL"
SNAPSHOT_COLUMNS = (
    *KEY,
    "value",
    "value_status",
    "raw_value",
    "geography_label_raw",
    "commodity_label_raw",
    "commodity_name",
)


@dataclass(frozen=True)
class PayloadRow:
    file_name: str
    kind: str
    uri: str
    sha256: str
    size_bytes: int
    http_status: int | None
    fetched_at: datetime | None


@dataclass(frozen=True)
class LoadCounts:
    cells_received: int
    versions_inserted: int
    versions_superseded: int
    observations_unchanged: int
    cells_quarantined: int


class UnsupportedRevision(PipelineError):
    # Temporary guard until ticket 04 implements supersede: never silently ignore a change.
    error_class = "unsupported_revision"


def start_run(
    database_url: str,
    run_id: UUID,
    dataset: str,
    requested_start: str | None,
    requested_end: str | None,
) -> None:
    with connect(database_url, autocommit=True) as conn:
        conn.execute(
            "INSERT INTO raw.ingestion_run"
            " (run_id, dataset, mode, requested_start, requested_end, status)"
            " VALUES (%s, %s, 'ingest', %s, %s, 'running')",
            (run_id, dataset, requested_start, requested_end),
        )


def fail_run(database_url: str, run_id: UUID, error_class: str, message: str) -> None:
    with connect(database_url, autocommit=True) as conn:
        conn.execute(
            "UPDATE raw.ingestion_run SET status = 'failed', finished_at = now(),"
            " error_class = %s, error_message = %s WHERE run_id = %s AND status = 'running'",
            (error_class, message[:2000], run_id),
        )


def load_snapshot(
    database_url: str,
    *,
    run_id: UUID,
    dataset: str,
    landing_uri: str,
    payloads: Sequence[PayloadRow],
    observations: Sequence[Observation],
    source_table_updated: str,
    resolved_years: Sequence[int],
    requests_made: int,
) -> LoadCounts:
    with connect(database_url) as conn, conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (dataset,))
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO raw.source_payload"
                " (run_id, file_name, kind, uri, sha256, size_bytes, http_status, fetched_at)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                [
                    (
                        run_id,
                        p.file_name,
                        p.kind,
                        p.uri,
                        p.sha256,
                        p.size_bytes,
                        p.http_status,
                        p.fetched_at,
                    )
                    for p in payloads
                ],
            )
        conn.execute(
            "CREATE TEMP TABLE snapshot ("
            " source_table_id text, geography_name text, commodity_code text, ref_year smallint,"
            " ref_period text, value numeric, value_status text, raw_value text,"
            " geography_label_raw text, commodity_label_raw text, commodity_name text"
            ") ON COMMIT DROP"
        )
        with conn.cursor().copy(
            f"COPY snapshot ({', '.join(SNAPSHOT_COLUMNS)}) FROM STDIN"
        ) as copy:
            for o in observations:
                c = o.cell
                copy.write_row(
                    (
                        o.source_table_id,
                        c.geography_name,
                        c.commodity_code,
                        c.ref_year,
                        c.ref_period,
                        o.value,
                        o.value_status,
                        o.raw_value,
                        o.geography_label_raw,
                        o.commodity_label_raw,
                        o.commodity_name,
                    )
                )

        changed = conn.execute(
            f"SELECT count(*) FROM snapshot s JOIN raw.psa_cpi_observation_version v"  # noqa: S608 - constant SQL fragments; values are bound
            f" ON {KEY_MATCH} AND {CURRENT} WHERE NOT ({SAME_VALUE})"
        ).fetchone()
        if changed and changed[0]:
            raise UnsupportedRevision(f"{changed[0]} observations changed value")

        unchanged = conn.execute(
            f"UPDATE raw.psa_cpi_observation_version v SET last_seen_run_id = %s"  # noqa: S608 - constant SQL fragments; values are bound
            f" FROM snapshot s WHERE {KEY_MATCH} AND {CURRENT} AND {SAME_VALUE}",
            (run_id,),
        ).rowcount
        columns = ", ".join(SNAPSHOT_COLUMNS)
        inserted = conn.execute(
            f"INSERT INTO raw.psa_cpi_observation_version"  # noqa: S608 - constant SQL fragments; values are bound
            f" ({columns}, first_seen_run_id, last_seen_run_id)"
            f" SELECT {', '.join('s.' + c for c in SNAPSHOT_COLUMNS)}, %(run)s, %(run)s"
            f" FROM snapshot s WHERE NOT EXISTS ("
            f"  SELECT 1 FROM raw.psa_cpi_observation_version v WHERE {KEY_MATCH} AND {CURRENT})",
            {"run": run_id},
        ).rowcount

        counts = LoadCounts(len(observations), inserted, 0, unchanged, 0)
        marked = conn.execute(
            "UPDATE raw.ingestion_run SET status = 'succeeded', finished_at = now(),"
            " landing_uri = %s, source_table_updated = %s, resolved_years = %s,"
            " requests_made = %s, cells_received = %s, versions_inserted = %s,"
            " versions_superseded = %s, observations_unchanged = %s, cells_quarantined = %s"
            " WHERE run_id = %s AND status = 'running'",
            (
                landing_uri,
                source_table_updated,
                list(resolved_years),
                requests_made,
                counts.cells_received,
                counts.versions_inserted,
                counts.versions_superseded,
                counts.observations_unchanged,
                counts.cells_quarantined,
                run_id,
            ),
        )
        if marked.rowcount != 1:
            # Never commit data without its run being marked succeeded (rolls back T1).
            raise PipelineError(f"run {run_id} is not 'running'; refusing to commit its load")
    return counts
