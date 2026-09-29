from pathlib import Path

import psycopg
import pytest
from pydantic import SecretStr

from phcol.core.settings import Settings
from phcol.pipeline.airflow_ingestion import run_psa_ingestion
from tests.support.fake_pxweb import FakePxWeb


@pytest.mark.parametrize(
    ("start", "end"),
    [(None, None), ("2026-02", "2026-04")],
    ids=("scheduled-full-snapshot", "manual-whole-year-range"),
)
def test_airflow_adapter_ingests_mocked_psa_into_postgres(
    migrated_db: str,
    tmp_path: Path,
    start: str | None,
    end: str | None,
) -> None:
    source = FakePxWeb()
    settings = Settings(
        database_url=SecretStr(migrated_db),
        landing_root=tmp_path,
        raw_storage_backend="filesystem",
    )

    run_id = run_psa_ingestion(
        start=start,
        end=end,
        settings=settings,
        transport=source.transport(),
    )

    with psycopg.connect(migrated_db) as conn:
        row = conn.execute(
            """
            SELECT status, requested_start, requested_end, resolved_years
            FROM raw.ingestion_run
            WHERE run_id = %s
            """,
            (run_id,),
        ).fetchone()
    assert row == ("succeeded", start, end, [2026])
    assert len(source.requests) == 6
