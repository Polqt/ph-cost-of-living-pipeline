"""Apply numbered SQL files in `phcol/db/sql/`, each once, tracked in raw.schema_migration."""

import logging
from importlib.resources import files

from phcol.db.connection import connect

log = logging.getLogger(__name__)

# Deliberately simple: forward-only, no down migrations. Adopt a migration tool if schema
# changes ever need rollbacks or branching.
BOOTSTRAP = """
CREATE SCHEMA IF NOT EXISTS raw;
CREATE TABLE IF NOT EXISTS raw.schema_migration (
    version    text PRIMARY KEY,
    applied_at timestamptz NOT NULL DEFAULT now()
);
"""


def migrate(database_url: str) -> list[str]:
    """Apply pending migrations; return the versions applied by this call."""
    scripts = sorted(
        (f for f in files("phcol.db").joinpath("sql").iterdir() if f.name.endswith(".sql")),
        key=lambda f: f.name,
    )
    applied_now: list[str] = []
    with connect(database_url) as conn, conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(hashtext('phcol.migrate'))")
        conn.execute(BOOTSTRAP)
        done = {r[0] for r in conn.execute("SELECT version FROM raw.schema_migration")}
        for script in scripts:
            version = script.name.removesuffix(".sql")
            if version in done:
                continue
            conn.execute(script.read_text(encoding="utf-8"))
            conn.execute("INSERT INTO raw.schema_migration (version) VALUES (%s)", (version,))
            applied_now.append(version)
            log.info("migration_applied", extra={"version": version})
    return applied_now
