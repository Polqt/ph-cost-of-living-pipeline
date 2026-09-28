from pathlib import Path

import psycopg
import pytest

from phcol.core.errors import PipelineError
from tests.support.fake_pxweb import FakePxWeb, Key
from tests.support.pipeline import SCOPE_2026, run_ingest, scalar


def test_isolated_bad_cells_are_quarantined_while_good_cells_load(
    migrated_db: str, tmp_path: Path
) -> None:
    fake = FakePxWeb()
    invalid: Key = ("PHILIPPINES", "0", 2026, "Jan")
    non_positive: Key = ("PHILIPPINES", "0", 2026, "Feb")
    fake.values.update({invalid: "broken", non_positive: "0"})

    result = run_ingest(fake, migrated_db, tmp_path)

    with psycopg.connect(migrated_db) as conn:
        rows = conn.execute(
            "SELECT rule, file_name, geography_name, raw_record->'values'"
            " FROM raw.quarantine WHERE run_id = %s ORDER BY rule",
            (result.run_id,),
        ).fetchall()
    assert [row[0] for row in rows] == ["invalid_value", "non_positive_value"]
    assert all(row[1].startswith("part-") and row[2] == "PHILIPPINES" for row in rows)
    assert (
        scalar(migrated_db, "SELECT count(*) FROM raw.psa_cpi_observation_version")
        == SCOPE_2026 - 2
    )
    assert (
        scalar(
            migrated_db,
            "SELECT cells_quarantined FROM raw.ingestion_run WHERE run_id = %s",
            (result.run_id,),
        )
        == 2
    )


def test_quarantine_over_one_percent_rolls_back_payloads_and_versions(
    migrated_db: str, tmp_path: Path
) -> None:
    fake = FakePxWeb()
    keys: list[Key] = [
        ("PHILIPPINES", "0" if commodity == 0 else f"{commodity:02d}", 2026, month)
        for commodity in range(14)
        for month in ("Jan", "Feb", "Mar")
    ]
    for key in keys[:40]:
        fake.values[key] = "broken"

    with pytest.raises(PipelineError, match=">1%"):
        run_ingest(fake, migrated_db, tmp_path)

    assert scalar(migrated_db, "SELECT status FROM raw.ingestion_run") == "failed"
    assert (
        scalar(migrated_db, "SELECT error_class FROM raw.ingestion_run") == "quarantine_threshold"
    )
    for table in ("psa_cpi_observation_version", "source_payload", "quarantine"):
        assert scalar(migrated_db, f"SELECT count(*) FROM raw.{table}") == 0
