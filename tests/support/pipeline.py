from pathlib import Path

import psycopg

from phcol.pipeline.ingest import RunResult, ingest
from phcol.pipeline.storage import RawStorage
from phcol.psa import client, cpi
from tests.support.fake_pxweb import FakePxWeb

SCOPE_2026 = 20 * 14 * 1 * 13  # geographies x commodities x year 2026 (scope floor) x periods


def run_ingest(
    fake: FakePxWeb,
    db_url: str,
    landing: Path,
    *,
    start: str | None = None,
    end: str | None = None,
    storage: RawStorage | None = None,
) -> RunResult:
    with client.new_http_client(transport=fake.transport()) as http:
        return ingest(
            cpi.DATASET,
            start=start,
            end=end,
            database_url=db_url,
            landing_root=landing,
            http=http,
            storage=storage,
            sleep=lambda _s: None,
        )


def scalar(db_url: str, sql: str, params: tuple[object, ...] = ()) -> object:
    with psycopg.connect(db_url) as conn:
        row = conn.execute(sql, params).fetchone()
    assert row is not None
    return row[0]
