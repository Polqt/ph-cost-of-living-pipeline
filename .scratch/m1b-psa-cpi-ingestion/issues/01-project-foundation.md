# 01 — Project foundation

Parent spec: `../spec.md` (M1B).

**What to build:** A developer can clone the repo, start PostgreSQL with one Docker Compose command, and apply the schema with `phcol migrate`. Every push runs lint, type checks, and tests (including against a real Postgres) in GitHub Actions. There is no ingestion yet. This ticket provides the ground every later ticket stands on: the uv project for the `phcol` package, settings from environment variables, structured JSON logging with run context, and a minimal migration runner.

**Blocked by:** None — can start immediately.

**Status:** ready-for-agent

- [ ] uv project on Python 3.13+ with a locked dependency set: runtime `httpx`, `psycopg` v3, `pydantic-settings`; dev `pytest`, `ruff`, `mypy`. Each dependency's reason is noted in the commit or PR description.
- [ ] Ruff (lint + format) and mypy strict configured; both pass on the (small) codebase.
- [ ] Docker Compose runs only PostgreSQL 17: bound to localhost, credentials from `.env`, with a healthcheck and a named volume. `.env.example` documents every variable with placeholders. No secrets are committed.
- [ ] Settings are read from environment variables (database URL, landing root). A missing required setting fails at startup and names the variable.
- [ ] Stdlib-only JSON logging to stdout. A context mechanism attaches `run_id` and `dataset` to every line once set. Secrets are never logged.
- [ ] `phcol migrate` applies numbered SQL files in order, records them in `raw.schema_migration`, and is a no-op when rerun.
- [ ] The CLI skeleton exposes `migrate` (with `ingest`/`replay` added by later tickets). Exit codes: 0 ok, 1 run failure, 2 usage error.
- [ ] pytest markers `integration` and `live` exist. Integration tests skip locally when no test database URL is set, and fail in CI when it is missing.
- [ ] GitHub Actions on push/PR: `uv sync --locked`, format check, lint, mypy, pytest excluding `live`, with a `postgres:17` service container. Superseded runs are cancelled.
- [ ] An integration test proves `migrate` on an empty database, and that rerunning it is a no-op.
