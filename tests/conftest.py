import os
from collections.abc import Iterator

import psycopg
import pytest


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
