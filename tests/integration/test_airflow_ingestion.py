from pathlib import Path
from uuid import uuid4

import httpx
import psycopg
import pytest
from pydantic import SecretStr

from phcol.core.errors import SourceRejected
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

    expected_run_id = uuid4()
    run_id = run_psa_ingestion(
        run_id=expected_run_id,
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
    assert run_id == str(expected_run_id)
    assert len(source.requests) == 6


def test_airflow_adapter_records_the_attempt_id_when_ingestion_fails(
    migrated_db: str, tmp_path: Path
) -> None:
    source = FakePxWeb()
    source.data_faults = [httpx.Response(400, content=b"rejected query")]
    settings = Settings(
        database_url=SecretStr(migrated_db),
        landing_root=tmp_path,
        raw_storage_backend="filesystem",
    )
    application_run_id = uuid4()

    with pytest.raises(SourceRejected):
        run_psa_ingestion(
            run_id=application_run_id,
            settings=settings,
            transport=source.transport(),
        )

    with psycopg.connect(migrated_db) as conn:
        row = conn.execute(
            "SELECT status, error_class FROM raw.ingestion_run WHERE run_id = %s",
            (application_run_id,),
        ).fetchone()

    assert row == ("failed", "source_rejected")
