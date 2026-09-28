from pathlib import Path

import psycopg
import pytest

from phcol.cli import main

SQL_DIR = Path(__file__).parents[2] / "src" / "phcol" / "db" / "sql"


def applied_versions(url: str) -> list[str]:
    with psycopg.connect(url) as conn:
        rows = conn.execute("SELECT version FROM raw.schema_migration ORDER BY version").fetchall()
    return [r[0] for r in rows]


@pytest.mark.integration
def test_migrate_applies_schema_to_empty_database(
    test_db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PHCOL_DATABASE_URL", test_db_url)

    assert main(["migrate"]) == 0

    shipped = sorted(p.stem for p in SQL_DIR.glob("*.sql"))
    assert shipped[0] == "001_raw_schema"
    assert applied_versions(test_db_url) == shipped


@pytest.mark.integration
def test_migrate_rerun_is_a_no_op(test_db_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PHCOL_DATABASE_URL", test_db_url)
    assert main(["migrate"]) == 0
    with psycopg.connect(test_db_url) as conn:
        first_applied_at = conn.execute("SELECT applied_at FROM raw.schema_migration").fetchall()

    assert main(["migrate"]) == 0

    with psycopg.connect(test_db_url) as conn:
        again = conn.execute("SELECT applied_at FROM raw.schema_migration").fetchall()
    assert again == first_applied_at
