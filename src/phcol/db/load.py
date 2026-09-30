from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from phcol.core.errors import InvalidRequest, PipelineError, QuarantineThresholdExceeded
from phcol.db.connection import connect
from phcol.psa.cpi import SOURCE_TABLE_ID, Cell, Observation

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
QUARANTINE_LIMIT = 0.01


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


def start_run(
    database_url: str,
    run_id: UUID,
    dataset: str,
    requested_start: str | None,
    requested_end: str | None,
    *,
    mode: str = "ingest",
    replay_of_run_id: UUID | None = None,
) -> None:
    with connect(database_url, autocommit=True) as conn:
        conn.execute(
            "INSERT INTO raw.ingestion_run"
            " (run_id, dataset, mode, replay_of_run_id, requested_start, requested_end, status)"
            " VALUES (%s, %s, %s, %s, %s, %s, 'running')",
            (run_id, dataset, mode, replay_of_run_id, requested_start, requested_end),
        )


def fail_run(database_url: str, run_id: UUID, error_class: str, message: str) -> None:
    with connect(database_url, autocommit=True) as conn:
        conn.execute(
            "UPDATE raw.ingestion_run SET status = 'failed', finished_at = now(),"
            " error_class = %s, error_message = %s WHERE run_id = %s AND status = 'running'",
            (error_class, message[:2000], run_id),
        )


def _refuse_rewind(
    conn: psycopg.Connection[Any], dataset: str, payloads: Sequence[PayloadRow]
) -> None:
    """A snapshot older than data already loaded would supersede newer versions with stale ones."""
    fetched = [p.fetched_at for p in payloads if p.fetched_at is not None]
    if not fetched:
        return
    row = conn.execute(
        "SELECT max(p.fetched_at) FROM raw.source_payload p"
        " JOIN raw.ingestion_run r USING (run_id)"
        " WHERE r.dataset = %s AND r.status = 'succeeded'",
        (dataset,),
    ).fetchone()
    newest = row[0] if row else None
    if newest is not None and newest > max(fetched):
        raise InvalidRequest(
            f"snapshot fetched {max(fetched).isoformat()} is older than loaded data fetched"
            f" {newest.isoformat()}; loading it would rewind newer observations"
        )


def load_snapshot(
    database_url: str,
    *,
    run_id: UUID,
    dataset: str,
    landing_uri: str,
    payloads: Sequence[PayloadRow],
    observations: Sequence[Observation],
    quarantined: Sequence[tuple[str, str, str, dict[str, object], Cell | None]],
    cells_received: int,
    source_table_updated: str,
    resolved_years: Sequence[int],
    requests_made: int,
    replay: bool = False,
) -> LoadCounts:
    with connect(database_url) as conn, conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (dataset,))
        if replay:  # concurrent ingests fetch milliseconds apart; only replay can be stale
            _refuse_rewind(conn, dataset, payloads)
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
            " geography_label_raw text, commodity_label_raw text, commodity_name text,"
            " file_name text, raw_record jsonb"
            ") ON COMMIT DROP"
        )
        with conn.cursor().copy(
            f"COPY snapshot ({', '.join((*SNAPSHOT_COLUMNS, 'file_name', 'raw_record'))}) "
            "FROM STDIN"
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
                        o.file_name,
                        Jsonb(o.raw_record or {}),
                    )
                )

        disappeared = conn.execute(
            "INSERT INTO raw.quarantine (run_id, file_name, rule, reason, source_table_id,"
            " geography_name, commodity_code, ref_year, ref_period, raw_record)"
            " SELECT %s, s.file_name, 'value_disappeared', 'available value became not_available',"
            " s.source_table_id, s.geography_name, s.commodity_code, s.ref_year, s.ref_period,"
            " s.raw_record FROM snapshot s"
            " JOIN raw.psa_cpi_observation_version v ON"
            " v.source_table_id = s.source_table_id"
            " AND v.geography_name = s.geography_name"
            " AND v.commodity_code = s.commodity_code"
            " AND v.ref_year = s.ref_year AND v.ref_period = s.ref_period"
            " WHERE v.superseded_by_run_id IS NULL AND v.value_status = 'available'"
            " AND s.value_status = 'not_available' RETURNING quarantine_id",
            (run_id,),
        ).rowcount
        conn.execute(
            "DELETE FROM snapshot s USING raw.psa_cpi_observation_version v"
            " WHERE v.source_table_id = s.source_table_id"
            " AND v.geography_name = s.geography_name"
            " AND v.commodity_code = s.commodity_code"
            " AND v.ref_year = s.ref_year AND v.ref_period = s.ref_period"
            " AND v.superseded_by_run_id IS NULL"
            " AND v.value_status = 'available' AND s.value_status = 'not_available'"
        )
        for file_name, rule, reason, record, cell in quarantined:
            conn.execute(
                "INSERT INTO raw.quarantine (run_id, file_name, rule, reason, source_table_id,"
                " geography_name, commodity_code, ref_year, ref_period, raw_record)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    run_id,
                    file_name,
                    rule,
                    reason,
                    SOURCE_TABLE_ID if cell else None,
                    cell.geography_name if cell else None,
                    cell.commodity_code if cell else None,
                    cell.ref_year if cell else None,
                    cell.ref_period if cell else None,
                    Jsonb(record),
                ),
            )
        total_quarantined = disappeared + len(quarantined)
        if cells_received and total_quarantined / cells_received > QUARANTINE_LIMIT:
            rule_counts = conn.execute(
                "SELECT rule, count(*) FROM raw.quarantine WHERE run_id = %s "
                "GROUP BY rule ORDER BY rule",
                (run_id,),
            ).fetchall()
            sample = conn.execute(
                "SELECT geography_name, commodity_code, ref_year, ref_period FROM raw.quarantine"
                " WHERE run_id = %s ORDER BY quarantine_id LIMIT 5",
                (run_id,),
            ).fetchall()
            raise QuarantineThresholdExceeded(
                f"{total_quarantined}/{cells_received} cells quarantined (>1%); "
                f"rules={rule_counts}, sample={sample}"
            )

        # Revision algorithm (docs/pipelines/idempotency.md): compare with the CURRENT version only.
        # Supersede before insert so the one-current-version index is never violated.
        # Bump unchanged BEFORE insert, or freshly inserted rows would count as unchanged.
        superseded = conn.execute(
            f"UPDATE raw.psa_cpi_observation_version v SET superseded_by_run_id = %s"  # noqa: S608 - constant SQL fragments; values are bound
            f" FROM snapshot s WHERE {KEY_MATCH} AND {CURRENT} AND NOT ({SAME_VALUE})",
            (run_id,),
        ).rowcount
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

        counts = LoadCounts(cells_received, inserted, superseded, unchanged, total_quarantined)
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


def set_replay_source(database_url: str, run_id: UUID, source_run_id: UUID) -> None:
    with connect(database_url, autocommit=True) as conn:
        conn.execute(
            "UPDATE raw.ingestion_run SET replay_of_run_id = %s "
            "WHERE run_id = %s AND mode = 'replay'",
            (source_run_id, run_id),
        )
