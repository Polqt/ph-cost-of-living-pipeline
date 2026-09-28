import threading
import time
from decimal import Decimal
from pathlib import Path
from typing import Any

import psycopg
import pytest

from phcol.pipeline.ingest import RunResult
from phcol.psa import cpi
from tests.support.fake_pxweb import FakePxWeb, Key, default_value
from tests.support.pipeline import SCOPE_2026, run_ingest, scalar

KEY: Key = ("PHILIPPINES", "0", 2026, "Jan")
A = default_value(KEY)
B = "999.9000000000000"


def versions(db_url: str) -> list[dict[str, Any]]:
    """All versions of KEY, oldest first."""
    with psycopg.connect(db_url) as conn, conn.cursor(row_factory=psycopg.rows.dict_row) as cur:
        return cur.execute(
            "SELECT value, raw_value, first_seen_run_id, superseded_by_run_id"
            " FROM raw.psa_cpi_observation_version"
            " WHERE geography_name = %s AND commodity_code = %s"
            " AND ref_year = %s AND ref_period = %s"
            " ORDER BY version_id",
            KEY,
        ).fetchall()


def run_counts(db_url: str, run: RunResult) -> tuple[object, ...]:
    return tuple(
        scalar(db_url, f"SELECT {col} FROM raw.ingestion_run WHERE run_id = %s", (run.run_id,))
        for col in ("versions_inserted", "versions_superseded", "observations_unchanged")
    )


def test_changed_value_supersedes_current_version(migrated_db: str, tmp_path: Path) -> None:
    fake = FakePxWeb()
    run_ingest(fake, migrated_db, tmp_path)
    fake.values[KEY] = B

    second = run_ingest(fake, migrated_db, tmp_path)

    old, new = versions(migrated_db)
    assert old["value"] == Decimal(A) and old["superseded_by_run_id"] == second.run_id
    assert new["value"] == Decimal(B) and new["superseded_by_run_id"] is None
    assert new["first_seen_run_id"] == second.run_id
    assert run_counts(migrated_db, second) == (1, 1, SCOPE_2026 - 1)


def test_value_returning_to_earlier_figure_is_a_third_version(
    migrated_db: str, tmp_path: Path
) -> None:
    fake = FakePxWeb()
    run_ingest(fake, migrated_db, tmp_path)
    fake.values[KEY] = B
    second = run_ingest(fake, migrated_db, tmp_path)
    del fake.values[KEY]  # back to A

    third = run_ingest(fake, migrated_db, tmp_path)

    first_a, b, second_a = versions(migrated_db)
    assert [v["value"] for v in (first_a, b, second_a)] == [Decimal(A), Decimal(B), Decimal(A)]
    assert first_a["superseded_by_run_id"] == second.run_id
    assert b["superseded_by_run_id"] == third.run_id
    assert second_a["superseded_by_run_id"] is None
    assert second_a["first_seen_run_id"] == third.run_id
    assert run_counts(migrated_db, third) == (1, 1, SCOPE_2026 - 1)


def test_late_publication_replaces_not_available(migrated_db: str, tmp_path: Path) -> None:
    fake = FakePxWeb()
    fake.values[KEY] = ".."
    run_ingest(fake, migrated_db, tmp_path)
    del fake.values[KEY]  # now published as A

    second = run_ingest(fake, migrated_db, tmp_path)

    unpublished, published = versions(migrated_db)
    assert unpublished["value"] is None and unpublished["superseded_by_run_id"] == second.run_id
    assert published["value"] == Decimal(A) and published["superseded_by_run_id"] is None


def test_available_value_disappearing_is_quarantined_and_kept_current(
    migrated_db: str, tmp_path: Path
) -> None:
    fake = FakePxWeb()
    first = run_ingest(fake, migrated_db, tmp_path)
    fake.values[KEY] = ".."

    second = run_ingest(fake, migrated_db, tmp_path)

    assert len(versions(migrated_db)) == 1
    assert versions(migrated_db)[0]["value"] == Decimal(A)
    assert (
        scalar(
            migrated_db,
            "SELECT rule FROM raw.quarantine WHERE run_id = %s AND geography_name = 'PHILIPPINES'"
            " AND commodity_code = '0' AND ref_year = 2026 AND ref_period = 'Jan'",
            (second.run_id,),
        )
        == "value_disappeared"
    )
    assert (
        scalar(
            migrated_db,
            "SELECT last_seen_run_id FROM raw.psa_cpi_observation_version"
            " WHERE geography_name = 'PHILIPPINES' AND commodity_code = '0'"
            " AND ref_year = 2026 AND ref_period = 'Jan'",
        )
        == first.run_id
    )
    assert scalar(
        migrated_db,
        "SELECT raw_record->'values' FROM raw.quarantine WHERE run_id = %s"
        " AND rule = 'value_disappeared' AND geography_name = 'PHILIPPINES'"
        " AND commodity_code = '0' AND ref_year = 2026 AND ref_period = 'Jan'",
        (second.run_id,),
    ) == [".."]


def test_padding_only_change_is_not_a_revision(migrated_db: str, tmp_path: Path) -> None:
    fake = FakePxWeb()
    run_ingest(fake, migrated_db, tmp_path)
    fake.values[KEY] = A.rstrip("0")  # "10x.y" vs "10x.y000000000000": same number

    second = run_ingest(fake, migrated_db, tmp_path)

    assert len(versions(migrated_db)) == 1
    assert run_counts(migrated_db, second) == (0, 0, SCOPE_2026)


def test_database_rejects_a_second_current_version(migrated_db: str, tmp_path: Path) -> None:
    run_ingest(FakePxWeb(), migrated_db, tmp_path)

    with pytest.raises(psycopg.errors.UniqueViolation), psycopg.connect(migrated_db) as conn:
        conn.execute(
            "INSERT INTO raw.psa_cpi_observation_version (source_table_id, geography_name,"
            " commodity_code, ref_year, ref_period, value, value_status, raw_value,"
            " geography_label_raw, commodity_label_raw, commodity_name,"
            " first_seen_run_id, last_seen_run_id)"
            " SELECT source_table_id, geography_name, commodity_code, ref_year, ref_period,"
            " value + 1, value_status, raw_value, geography_label_raw, commodity_label_raw,"
            " commodity_name, gen_random_uuid(), last_seen_run_id"
            " FROM raw.psa_cpi_observation_version LIMIT 1"
        )


def test_database_failure_mid_load_rolls_back_and_rerun_recovers(
    migrated_db: str, tmp_path: Path
) -> None:
    fake = FakePxWeb()
    with psycopg.connect(migrated_db) as conn:
        conn.execute(
            "CREATE FUNCTION raw.fail_observation_insert() RETURNS trigger LANGUAGE plpgsql"
            " AS $$ BEGIN RAISE EXCEPTION 'injected load failure'; END $$"
        )
        conn.execute(
            "CREATE TRIGGER fail_observation_insert BEFORE INSERT ON "
            "raw.psa_cpi_observation_version"
            " FOR EACH ROW EXECUTE FUNCTION raw.fail_observation_insert()"
        )
    with pytest.raises(psycopg.Error, match="injected load failure"):
        run_ingest(fake, migrated_db, tmp_path)
    assert scalar(migrated_db, "SELECT status FROM raw.ingestion_run") == "failed"
    assert scalar(migrated_db, "SELECT error_class FROM raw.ingestion_run") == "database_failed"
    for table in ("psa_cpi_observation_version", "source_payload", "quarantine"):
        assert scalar(migrated_db, f"SELECT count(*) FROM raw.{table}") == 0
    with psycopg.connect(migrated_db) as conn:
        conn.execute("DROP TRIGGER fail_observation_insert ON raw.psa_cpi_observation_version")
        conn.execute("DROP FUNCTION raw.fail_observation_insert()")

    rerun = run_ingest(fake, migrated_db, tmp_path)
    assert (
        scalar(
            migrated_db,
            "SELECT count(*) FROM raw.psa_cpi_observation_version "
            "WHERE superseded_by_run_id IS NULL",
        )
        == SCOPE_2026
    )
    assert (
        scalar(
            migrated_db, "SELECT status FROM raw.ingestion_run WHERE run_id = %s", (rerun.run_id,)
        )
        == "succeeded"
    )


def test_concurrent_runs_are_serialized_by_the_dataset_lock(
    migrated_db: str, tmp_path: Path
) -> None:
    results: list[RunResult] = []
    errors: list[Exception] = []

    def worker(n: int) -> None:
        try:
            results.append(run_ingest(FakePxWeb(), migrated_db, tmp_path / str(n)))
        except Exception as e:
            errors.append(e)

    # Hold the dataset lock so both loads are forced to overlap at it, then release.
    with psycopg.connect(migrated_db) as holder, holder.transaction():
        holder.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (cpi.DATASET,))
        threads = [threading.Thread(target=worker, args=(n,)) for n in range(2)]
        for t in threads:
            t.start()
        deadline = time.monotonic() + 30
        while waiting_on_advisory_lock(migrated_db) < 2:
            assert time.monotonic() < deadline, "both runs never reached the load lock"
            time.sleep(0.05)
    for t in threads:
        t.join()

    assert errors == []
    counts = sorted(run_counts(migrated_db, r) for r in results)
    assert counts == [(0, 0, SCOPE_2026), (SCOPE_2026, 0, 0)]
    assert scalar(migrated_db, "SELECT count(*) FROM raw.psa_cpi_observation_version") == SCOPE_2026


def waiting_on_advisory_lock(db_url: str) -> int:
    return int(
        str(
            scalar(
                db_url,
                "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND NOT granted",
            )
        )
    )
