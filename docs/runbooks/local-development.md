# Local development

Set up PostgreSQL, load the scoped PSA CPI series, and verify an idempotent rerun.

## Prerequisites

- Python 3.13+, [uv](https://docs.astral.sh/uv/), and Docker with Compose.
- Network access to the PSA OpenSTAT API for ingestion.

## Steps

1. Create local settings and replace the placeholder password:

   ```powershell
   Copy-Item .env.example .env
   ```

   Keep `.env` local. `PHCOL_DATABASE_URL` must match the Compose database credentials;
   `PHCOL_TEST_DATABASE_URL` points to the separate `phcol_test` database.

2. Start PostgreSQL and install the locked environment:

   ```powershell
   docker compose up -d --wait
   uv sync --locked
   ```

3. Create the raw schema and ingest the current M1 scope:

   ```powershell
   uv run phcol migrate
   uv run phcol ingest --dataset psa_cpi_2018_newgeo
   ```

   The command prints a `run_id`. Payloads are under
   `data/landing/source=psa/dataset=psa_cpi_2018_newgeo/`, partitioned by extract date and run.
   A run folder is complete only when it contains `manifest.json`.

4. Rerun the same command. Then verify both runs and current-version uniqueness:

   ```sql
   -- Open with: docker compose exec postgres psql -U phcol -d phcol
   SELECT run_id, status, requested_start, requested_end, resolved_years,
          requests_made, cells_received, versions_inserted,
          observations_unchanged, cells_quarantined,
          round(extract(epoch FROM finished_at - started_at)::numeric, 2) AS duration_s
   FROM raw.ingestion_run
   WHERE dataset = 'psa_cpi_2018_newgeo' AND mode = 'ingest'
   ORDER BY started_at DESC
   LIMIT 2;

   SELECT count(*) AS current_versions,
          count(DISTINCT (source_table_id, geography_name, commodity_code, ref_year, ref_period))
            AS distinct_current_keys
   FROM raw.psa_cpi_observation_version
   WHERE superseded_by_run_id IS NULL;
   ```

   Both runs should succeed. The latest rerun should have `versions_inserted = 0` and
   `observations_unchanged = cells_received - cells_quarantined`. The two current-version counts
   must match. `requests_made` and `duration_s` are the figures to record when doing a fresh
   full-scope verification.

5. Run the local checks (the live source test is excluded):

   ```powershell
   uv run ruff format --check .
   uv run ruff check .
   uv run mypy src tests
   uv run pytest -m "not live"
   ```

## Build the monthly CPI mart

After a successful ingest or replay, use the local environment variables from `.env` to build the
current monthly CPI models in PostgreSQL:

```powershell
uv run --env-file .env dbt build --project-dir dbt --profiles-dir dbt --target dev
```

The dbt project reads `raw` and writes to target-scoped staging and marts schemas. The monthly fact
contains Jan–Dec observations only; `Ave` is published separately in `fct_cpi_annual_average` at
annual grain, without recalculating its value from monthly CPI. `not_available` rows stay present
with a NULL CPI value and their status. YoY uses the exact same calendar month one year earlier and
matches the same source table, geography, and commodity. It stays NULL when either comparison is
missing or unavailable; current 2026 data has no 2025 baseline, so its YoY values are NULL. A dbt
build must be rerun after ingest or replay for table-materialized marts to reflect accepted raw
revisions and recompute YoY. No PSA request is made by dbt.

## Optional live smoke test

The smoke test fetches PSA table metadata, then requests and validates one CPI cell. It makes two
HTTP requests, writes no database rows, and is excluded from ordinary test runs and CI:

```powershell
uv run pytest tests/live/test_psa_live.py -m live -q
```

## Live verification record

Verified 2026-09-28 against PSA OpenSTAT using the separate, initially empty `phcol_test` database;
it contained zero observation versions before the first run. The source listing reported
`2026-09-04T09:26:28` as its update stamp. The full-scope run inserted all 3,640 cells. Its
immediate rerun inserted zero versions and found all 3,640 unchanged. Both runs succeeded with 6
requests and no quarantined cells.

| Run | Run ID | Duration |
|---|---|---:|
| Full-scope ingest | `fdf3a5ee-83d5-40ba-adda-3db269be5018` | 8.28 s |
| Immediate rerun | `6f8e0a65-38c7-481f-916a-922f11ac7287` | 5.30 s |

## Replay

To rebuild an empty or restored database from a complete landing, use:

```powershell
uv run phcol replay --run-dir "C:\path\to\run-folder"
```

Replay makes no source requests. It rebuilds from a landing; it does not rewind a newer database.

## Stop if

- The API reports `source_blocked`: stop retries and follow [source schema change](source-schema-change.md)
  for the run lookup and safe recovery steps.
- The database is not healthy or `phcol migrate` fails: resolve that before ingesting.
- A run remains `running`: its outcome is unknown; follow the recovery steps in
  [source schema change](source-schema-change.md) before deciding whether to rerun.
