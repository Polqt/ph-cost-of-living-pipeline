import json
from pathlib import Path

import psycopg
import pytest

from phcol.core.errors import ContractViolation
from tests.support.fake_pxweb import FakePxWeb, default_value
from tests.support.fixtures import EXTRA_VARIABLE, psa_fixture
from tests.support.pipeline import SCOPE_2026, run_ingest, scalar


def psa_data_with_empty_rows() -> bytes:
    """Real PSA columns with no rows: PXWeb's HTTP 200 answer to an invalid selection."""
    doc = json.loads(psa_fixture("0012M4ACP22_data_sample.json").decode("utf-8-sig"))
    doc["data"] = []
    return b"\xef\xbb\xbf" + json.dumps(doc).encode()


def assert_failed_with_nothing_loaded(db: str, rule: str, exc: ContractViolation) -> None:
    assert exc.rule == rule
    assert scalar(db, "SELECT status FROM raw.ingestion_run") == "failed"
    assert scalar(db, "SELECT error_class FROM raw.ingestion_run") == "contract_violation"
    for table in ("psa_cpi_observation_version", "source_payload", "quarantine"):
        assert scalar(db, f"SELECT count(*) FROM raw.{table}") == 0


@pytest.mark.parametrize(
    ("body", "rule"),
    [
        (psa_data_with_empty_rows(), "row_count"),
        (b"\xef\xbb\xbf{", "malformed_json"),
    ],
    ids=["empty_data", "malformed_json"],
)
def test_broken_data_response_fails_run_and_loads_nothing(
    migrated_db: str, tmp_path: Path, body: bytes, rule: str
) -> None:
    fake = FakePxWeb()
    fake.data_override = body

    with pytest.raises(ContractViolation) as e:
        run_ingest(fake, migrated_db, tmp_path)

    assert_failed_with_nothing_loaded(migrated_db, rule, e.value)


def test_additional_metadata_variable_fails_run(migrated_db: str, tmp_path: Path) -> None:
    fake = FakePxWeb()
    meta = json.loads(fake.metadata.decode("utf-8-sig"))
    meta["variables"].append(dict(EXTRA_VARIABLE))
    fake.metadata = json.dumps(meta).encode()

    with pytest.raises(ContractViolation) as e:
        run_ingest(fake, migrated_db, tmp_path)

    assert_failed_with_nothing_loaded(migrated_db, "variables", e.value)


def test_reordered_positional_codes_still_attribute_every_value(
    migrated_db: str, tmp_path: Path
) -> None:
    fake = FakePxWeb()
    meta = json.loads(fake.metadata.decode("utf-8-sig"))
    for variable in meta["variables"]:  # same labels, every positional code reassigned
        variable["valueTexts"].reverse()
    fake.metadata = json.dumps(meta).encode()

    run_ingest(fake, migrated_db, tmp_path)

    with psycopg.connect(migrated_db) as conn:
        rows = conn.execute(
            "SELECT geography_name, commodity_code, ref_year, ref_period, raw_value"
            " FROM raw.psa_cpi_observation_version"
        ).fetchall()
    assert len(rows) == SCOPE_2026
    assert all(raw == default_value((g, c, y, p)) for g, c, y, p, raw in rows)


def test_contract_version_is_recorded_in_manifest(migrated_db: str, tmp_path: Path) -> None:
    result = run_ingest(FakePxWeb(), migrated_db, tmp_path)

    manifest = json.loads((result.landing_folder / "manifest.json").read_bytes())
    assert manifest["contract_version"] == 1


def test_new_out_of_scope_label_warns_and_run_succeeds(
    migrated_db: str, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    fake = FakePxWeb()
    meta = json.loads(fake.metadata.decode("utf-8-sig"))
    geo = next(v for v in meta["variables"] if v["code"] == "Geolocation")
    geo["values"].append("120")
    geo["valueTexts"].append("....New Province")
    fake.metadata = json.dumps(meta).encode()

    result = run_ingest(fake, migrated_db, tmp_path)

    assert result.status == "succeeded"
    warnings = [r for r in caplog.records if r.getMessage() == "contract_warning"]
    assert any("New Province" in str(getattr(r, "detail", "")) for r in warnings)
