"""Transactional version writes for DOE NCR observations."""

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from psycopg import sql

from phcol.core.errors import PipelineError
from phcol.db.connection import connect
from phcol.doe import DATASET
from phcol.doe.ncr_pdf import NcrReport

UNIT = "PHP/liter"

BUSINESS_KEY = (
    "report_period_start",
    "report_period_end",
    "area_label_raw",
    "product_label_raw",
    "measure_label_raw",
)
KEY_MATCH = sql.SQL(" AND ").join(
    sql.SQL("v.{key} = s.{key}").format(key=sql.Identifier(key)) for key in BUSINESS_KEY
)
SNAPSHOT_COLUMNS = (
    *BUSINESS_KEY,
    "value",
    "unit",
    "value_status",
    "raw_value_token",
)


@dataclass(frozen=True)
class DoeLoadCounts:
    observations_received: int
    versions_inserted: int
    versions_superseded: int
    observations_unchanged: int


def load_observations(
    database_url: str,
    *,
    run_id: UUID,
    reports: Sequence[NcrReport],
) -> DoeLoadCounts:
    """Insert or revise all parsed reports for one DOE run in a single transaction."""
    observations = [
        (report, observation) for report in reports for observation in report.observations
    ]
    if not observations:
        raise PipelineError("DOE NCR load has no observations")

    with connect(database_url) as conn, conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(hashtext('doe.ncr_retail_pump_prices'))")
        run = conn.execute(
            "SELECT dataset, status FROM raw.ingestion_run WHERE run_id = %s FOR UPDATE",
            (run_id,),
        ).fetchone()
        if run != (DATASET, "running"):
            raise PipelineError(f"run {run_id} is not a running DOE NCR ingestion run")

        conn.execute(
            "CREATE TEMP TABLE doe_snapshot ("
            " report_period_start date NOT NULL, report_period_end date NOT NULL,"
            " area_label_raw text NOT NULL, product_label_raw text NOT NULL,"
            " measure_label_raw text NOT NULL, value numeric, unit text NOT NULL,"
            " value_status text NOT NULL, raw_value_token text NOT NULL,"
            " PRIMARY KEY (report_period_start, report_period_end, area_label_raw,"
            " product_label_raw, measure_label_raw)) ON COMMIT DROP"
        )
        insert_snapshot = sql.SQL("INSERT INTO doe_snapshot ({}) VALUES ({})").format(
            sql.SQL(", ").join(map(sql.Identifier, SNAPSHOT_COLUMNS)),
            sql.SQL(", ").join(sql.Placeholder() for _ in SNAPSHOT_COLUMNS),
        )
        with conn.cursor() as cursor:
            cursor.executemany(
                insert_snapshot,
                [
                    (
                        report.period_start,
                        report.period_end,
                        observation.source_area_label,
                        observation.source_product_label,
                        observation.source_measure_label,
                        observation.common_price,
                        UNIT,
                        observation.value_status,
                        observation.common_price_token,
                    )
                    for report, observation in observations
                ],
            )

        changed = conn.execute(
            sql.SQL(
                "UPDATE raw.doe_ncr_observation_version AS v"
                " SET superseded_by_run_id = %s FROM doe_snapshot AS s"
                " WHERE {key_match} AND v.superseded_by_run_id IS NULL"
                " AND (v.value_status <> s.value_status OR v.value IS DISTINCT FROM s.value)"
            ).format(key_match=KEY_MATCH),
            (run_id,),
        ).rowcount
        unchanged = conn.execute(
            sql.SQL(
                "UPDATE raw.doe_ncr_observation_version AS v"
                " SET last_seen_run_id = %s FROM doe_snapshot AS s"
                " WHERE {key_match} AND v.superseded_by_run_id IS NULL"
                " AND v.value_status = s.value_status AND v.value IS NOT DISTINCT FROM s.value"
            ).format(key_match=KEY_MATCH),
            (run_id,),
        ).rowcount
        columns = sql.SQL(", ").join(
            map(sql.Identifier, (*SNAPSHOT_COLUMNS, "first_seen_run_id", "last_seen_run_id"))
        )
        select_columns = sql.SQL(", ").join(
            sql.SQL("s.{}").format(sql.Identifier(name)) for name in SNAPSHOT_COLUMNS
        )
        inserted = conn.execute(
            sql.SQL(
                "INSERT INTO raw.doe_ncr_observation_version ({columns}) "
                "SELECT {values}, %s, %s FROM doe_snapshot AS s "
                "WHERE NOT EXISTS (SELECT 1 FROM raw.doe_ncr_observation_version AS v "
                "WHERE {key_match} AND v.superseded_by_run_id IS NULL)"
            ).format(
                columns=columns,
                values=select_columns,
                key_match=KEY_MATCH,
            ),
            (run_id, run_id),
        ).rowcount

    return DoeLoadCounts(
        observations_received=len(observations),
        versions_inserted=inserted,
        versions_superseded=changed,
        observations_unchanged=unchanged,
    )
