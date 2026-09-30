from pathlib import Path

import httpx
import pytest

from phcol.core.errors import InvalidRequest, PipelineError
from tests.support.fake_pxweb import FakePxWeb
from tests.support.pipeline import SCOPE_2026, run_ingest, scalar


def data_posts(fake: FakePxWeb) -> int:
    return sum(r.method == "POST" for r in fake.requests)


def test_transient_data_failures_heal_and_run_succeeds(migrated_db: str, tmp_path: Path) -> None:
    fake = FakePxWeb()
    fake.data_faults = [httpx.ReadTimeout("read timed out"), httpx.Response(503)]

    result = run_ingest(fake, migrated_db, tmp_path)

    assert result.status == "succeeded"
    assert scalar(migrated_db, "SELECT count(*) FROM raw.psa_cpi_observation_version") == SCOPE_2026
    assert scalar(migrated_db, "SELECT requests_made FROM raw.ingestion_run") == len(fake.requests)


def test_rerun_after_interrupted_fetch_recovers_cleanly(migrated_db: str, tmp_path: Path) -> None:
    fake = FakePxWeb()
    fake.data_faults = [None, *[httpx.ReadError("connection closed") for _ in range(4)]]

    with pytest.raises(PipelineError):
        run_ingest(fake, migrated_db, tmp_path)
    assert scalar(migrated_db, "SELECT status FROM raw.ingestion_run") == "failed"
    for table in ("psa_cpi_observation_version", "source_payload", "quarantine"):
        assert scalar(migrated_db, f"SELECT count(*) FROM raw.{table}") == 0

    result = run_ingest(fake, migrated_db, tmp_path)
    assert (
        scalar(
            migrated_db, "SELECT status FROM raw.ingestion_run WHERE run_id = %s", (result.run_id,)
        )
        == "succeeded"
    )
    assert scalar(migrated_db, "SELECT count(*) FROM raw.psa_cpi_observation_version") == SCOPE_2026


@pytest.mark.parametrize(("start", "end"), [("2025-12", None), (None, "2025-12")])
def test_range_before_scope_is_rejected_without_run_row_or_network(
    migrated_db: str, tmp_path: Path, start: str | None, end: str | None
) -> None:
    fake = FakePxWeb()

    with pytest.raises(InvalidRequest, match="backcast tables"):
        run_ingest(fake, migrated_db, tmp_path, start=start, end=end)

    assert fake.requests == []
    assert scalar(migrated_db, "SELECT count(*) FROM raw.ingestion_run") == 0


@pytest.mark.parametrize(
    ("faults", "error_class", "attempts"),
    [
        ([httpx.Response(503) for _ in range(4)], "source_unavailable", 4),
        (
            [httpx.Response(404, content=b"<html>404 - File or directory not found.</html>")],
            "source_rejected",
            1,
        ),
        ([httpx.Response(400)], "source_rejected", 1),
        ([httpx.Response(403, headers={"cf-mitigated": "challenge"})], "source_blocked", 1),
    ],
    ids=["503_exhausted", "404_html", "400", "cloudflare_403"],
)
def test_source_failure_fails_run_with_its_class_and_loads_nothing(
    migrated_db: str,
    tmp_path: Path,
    faults: list[httpx.Response | Exception | None],
    error_class: str,
    attempts: int,
) -> None:
    fake = FakePxWeb()
    fake.data_faults = faults

    with pytest.raises(PipelineError):
        run_ingest(fake, migrated_db, tmp_path)

    assert data_posts(fake) == attempts
    assert scalar(migrated_db, "SELECT status FROM raw.ingestion_run") == "failed"
    assert scalar(migrated_db, "SELECT error_class FROM raw.ingestion_run") == error_class
    for table in ("psa_cpi_observation_version", "source_payload", "quarantine"):
        assert scalar(migrated_db, f"SELECT count(*) FROM raw.{table}") == 0
    (folder,) = tmp_path.rglob("run=*")
    assert any(folder.iterdir())  # metadata was landed before the data request failed
    assert not (folder / "manifest.json").exists()
