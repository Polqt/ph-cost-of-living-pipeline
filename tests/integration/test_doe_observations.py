from __future__ import annotations

from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
import pytest

from phcol.db import doe_load, load
from phcol.doe import DATASET
from phcol.doe.ncr_pdf import NcrReport, parse_ncr_report

FIXTURES = Path(__file__).parents[1] / "fixtures" / "doe"


@pytest.mark.integration
def test_migration_creates_versioned_doe_observation_table(migrated_db: str) -> None:
    with psycopg.connect(migrated_db) as conn:
        columns = {
            row[0]
            for row in conn.execute(
                "SELECT column_name FROM information_schema.columns"
                " WHERE table_schema = 'raw' AND table_name = 'doe_ncr_observation_version'"
            ).fetchall()
        }
        indexes = conn.execute(
            "SELECT indexdef FROM pg_indexes"
            " WHERE schemaname = 'raw' AND tablename = 'doe_ncr_observation_version'"
        ).fetchall()

    assert {
        "report_period_start",
        "report_period_end",
        "area_label_raw",
        "product_label_raw",
        "measure_label_raw",
        "value",
        "unit",
        "value_status",
        "raw_value_token",
        "first_seen_run_id",
        "last_seen_run_id",
        "superseded_by_run_id",
    } <= columns
    assert any("WHERE (superseded_by_run_id IS NULL)" in row[0] for row in indexes)


def test_loader_persists_source_measure_unit_and_unavailable_tokens(migrated_db: str) -> None:
    report = parse_ncr_report((FIXTURES / "ncr-2026-07-28.pdf").read_bytes())
    run_id = _start_run(migrated_db)

    result = doe_load.load_observations(migrated_db, run_id=run_id, reports=(report,))

    assert result.observations_received == len(report.observations) == 84
    assert (
        result.versions_inserted,
        result.versions_superseded,
        result.observations_unchanged,
    ) == (
        84,
        0,
        0,
    )
    with psycopg.connect(migrated_db) as conn:
        available = conn.execute(
            "SELECT value, unit, value_status, raw_value_token, area_label_raw,"
            " product_label_raw, measure_label_raw, first_seen_run_id, last_seen_run_id"
            " FROM raw.doe_ncr_observation_version"
            " WHERE area_label_raw = 'Caloocan City' AND product_label_raw = 'RON 91'"
        ).fetchone()
        unavailable = conn.execute(
            "SELECT value, unit, value_status, raw_value_token, first_seen_run_id"
            " FROM raw.doe_ncr_observation_version"
            " WHERE area_label_raw = 'Navotas City' AND product_label_raw = 'RON 100'"
        ).fetchone()

    assert available == (
        Decimal("85.60"),
        "PHP/liter",
        "available",
        "85.60",
        "Caloocan City",
        "RON 91",
        "COMMON PRICE",
        run_id,
        run_id,
    )
    assert unavailable == (None, "PHP/liter", "not_available", "", run_id)


def test_loader_updates_last_seen_without_creating_a_version(migrated_db: str) -> None:
    report = _one_fixture_observation()
    first_run = _start_run(migrated_db)
    second_run = _start_run(migrated_db)

    first = doe_load.load_observations(migrated_db, run_id=first_run, reports=(report,))
    second = doe_load.load_observations(migrated_db, run_id=second_run, reports=(report,))

    assert first.versions_inserted == 1
    assert second.versions_inserted == 0
    assert second.versions_superseded == 0
    assert second.observations_unchanged == 1
    with psycopg.connect(migrated_db) as conn:
        rows = conn.execute(
            "SELECT first_seen_run_id, last_seen_run_id, superseded_by_run_id"
            " FROM raw.doe_ncr_observation_version"
        ).fetchall()
    assert rows == [(first_run, second_run, None)]


def test_loader_retains_a_to_b_to_a_revision_history(migrated_db: str) -> None:
    report = _one_fixture_observation()
    observation = report.observations[0]
    assert observation.common_price is not None
    changed = replace(
        observation,
        common_price=observation.common_price + Decimal("1.00"),
        common_price_token=str(observation.common_price + Decimal("1.00")),
    )
    first_run, second_run, third_run = (_start_run(migrated_db) for _ in range(3))

    doe_load.load_observations(migrated_db, run_id=first_run, reports=(report,))
    doe_load.load_observations(
        migrated_db,
        run_id=second_run,
        reports=(replace(report, observations=(changed,)),),
    )
    doe_load.load_observations(migrated_db, run_id=third_run, reports=(report,))

    with psycopg.connect(migrated_db) as conn:
        rows = conn.execute(
            "SELECT value, first_seen_run_id, superseded_by_run_id"
            " FROM raw.doe_ncr_observation_version ORDER BY version_id"
        ).fetchall()
    assert rows == [
        (observation.common_price, first_run, second_run),
        (changed.common_price, second_run, third_run),
        (observation.common_price, third_run, None),
    ]


def test_unavailable_transition_is_retained_as_a_source_version(migrated_db: str) -> None:
    report = _one_fixture_observation()
    observation = report.observations[0]
    unavailable = replace(
        observation,
        common_price=None,
        common_price_token="#N/A",
        value_status="not_available",
    )
    first_run, second_run = (_start_run(migrated_db) for _ in range(2))

    doe_load.load_observations(migrated_db, run_id=first_run, reports=(report,))
    result = doe_load.load_observations(
        migrated_db,
        run_id=second_run,
        reports=(replace(report, observations=(unavailable,)),),
    )

    assert result.versions_superseded == result.versions_inserted == 1
    with psycopg.connect(migrated_db) as conn:
        rows = conn.execute(
            "SELECT value, value_status, raw_value_token, superseded_by_run_id"
            " FROM raw.doe_ncr_observation_version ORDER BY version_id"
        ).fetchall()
    assert rows == [
        (observation.common_price, "available", observation.common_price_token, second_run),
        (None, "not_available", "#N/A", None),
    ]


def test_loader_rejects_duplicate_keys_in_report_before_persisting(migrated_db: str) -> None:
    report = _one_fixture_observation()
    duplicate_report = replace(
        report, observations=(report.observations[0], report.observations[0])
    )
    run_id = _start_run(migrated_db)

    with pytest.raises(psycopg.errors.UniqueViolation):
        doe_load.load_observations(migrated_db, run_id=run_id, reports=(duplicate_report,))

    with psycopg.connect(migrated_db) as conn:
        assert conn.execute("SELECT count(*) FROM raw.doe_ncr_observation_version").fetchone() == (
            0,
        )


def test_database_enforces_one_current_version_and_status_value_consistency(
    migrated_db: str,
) -> None:
    report = _one_fixture_observation()
    first_run, second_run = (_start_run(migrated_db) for _ in range(2))
    doe_load.load_observations(migrated_db, run_id=first_run, reports=(report,))
    row = report.observations[0]

    with psycopg.connect(migrated_db) as conn:
        with conn.transaction(), pytest.raises(psycopg.errors.UniqueViolation):
            conn.execute(
                "INSERT INTO raw.doe_ncr_observation_version"
                " (report_period_start, report_period_end, area_label_raw, product_label_raw,"
                " measure_label_raw, value, unit, value_status, raw_value_token,"
                " first_seen_run_id, last_seen_run_id)"
                " VALUES (%s, %s, %s, %s, %s, %s, 'PHP/liter', 'available', %s, %s, %s)",
                (
                    report.period_start,
                    report.period_end,
                    row.source_area_label,
                    row.source_product_label,
                    row.source_measure_label,
                    row.common_price,
                    row.common_price_token,
                    second_run,
                    second_run,
                ),
            )
        with conn.transaction(), pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(
                "INSERT INTO raw.doe_ncr_observation_version"
                " (report_period_start, report_period_end, area_label_raw, product_label_raw,"
                " measure_label_raw, value, unit, value_status, raw_value_token,"
                " first_seen_run_id, last_seen_run_id)"
                " VALUES (%s, %s, %s, 'NEW PRODUCT', %s, NULL, 'PHP/liter', 'available',"
                " '85.60', %s, %s)",
                (
                    report.period_start,
                    report.period_end,
                    row.source_area_label,
                    row.source_measure_label,
                    second_run,
                    second_run,
                ),
            )


def test_loader_rolls_back_prior_supersession_when_insert_fails(migrated_db: str) -> None:
    report = _one_fixture_observation()
    observation = report.observations[0]
    assert observation.common_price is not None
    changed = replace(
        observation,
        common_price=observation.common_price + Decimal("1.00"),
        common_price_token=str(observation.common_price + Decimal("1.00")),
    )
    first_run, second_run = (_start_run(migrated_db) for _ in range(2))
    doe_load.load_observations(migrated_db, run_id=first_run, reports=(report,))
    with psycopg.connect(migrated_db) as conn:
        conn.execute(
            "CREATE FUNCTION raw.fail_doe_observation_insert() RETURNS trigger"
            " LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'injected DOE insert failure'; END $$"
        )
        conn.execute(
            "CREATE TRIGGER fail_doe_observation_insert BEFORE INSERT ON "
            "raw.doe_ncr_observation_version FOR EACH ROW"
            " EXECUTE FUNCTION raw.fail_doe_observation_insert()"
        )

    with pytest.raises(psycopg.Error, match="injected DOE insert failure"):
        doe_load.load_observations(
            migrated_db,
            run_id=second_run,
            reports=(replace(report, observations=(changed,)),),
        )

    with psycopg.connect(migrated_db) as conn:
        rows = conn.execute(
            "SELECT value, superseded_by_run_id FROM raw.doe_ncr_observation_version"
        ).fetchall()
        conn.execute("DROP TRIGGER fail_doe_observation_insert ON raw.doe_ncr_observation_version")
        conn.execute("DROP FUNCTION raw.fail_doe_observation_insert()")
    assert rows == [(observation.common_price, None)]


def _one_fixture_observation() -> NcrReport:
    report = parse_ncr_report((FIXTURES / "ncr-2026-07-28.pdf").read_bytes())
    observation = next(
        row
        for row in report.observations
        if row.area == "Caloocan City" and row.product == "RON 91"
    )
    return replace(report, observations=(observation,))


def _start_run(database_url: str) -> UUID:
    run_id = uuid4()
    load.start_run(database_url, run_id, DATASET, "2026-08", "2026-08")
    return run_id
