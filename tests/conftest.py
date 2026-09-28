import os
from collections.abc import Iterator

import psycopg
import pytest

from phcol.db.migrate import migrate


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Everything under tests/integration/ is an integration test; no per-test marker needed."""
    for item in items:
        if "integration" in item.path.parts:
            item.add_marker(pytest.mark.integration)


@pytest.fixture
def test_db_url() -> Iterator[str]:
    """Empty test database (no `raw` schema). Skips locally without a test DB; fails in CI."""
    url = os.environ.get("PHCOL_TEST_DATABASE_URL")
    if not url:
        if os.environ.get("CI"):
            pytest.fail("PHCOL_TEST_DATABASE_URL must be set in CI")
        pytest.skip("PHCOL_TEST_DATABASE_URL not set")
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("DROP SCHEMA IF EXISTS raw CASCADE")
    yield url


@pytest.fixture
def migrated_db(test_db_url: str) -> str:
    """Empty test database with all migrations applied."""
    migrate(test_db_url)
    return test_db_url
