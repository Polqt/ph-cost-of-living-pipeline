# Local development

Set up PostgreSQL, load the scoped PSA CPI series, and verify an idempotent rerun.

## Prerequisites

- Python 3.13+, [uv](https://docs.astral.sh/uv/), and Docker with Compose.
- Network access to the PSA OpenSTAT API for ingestion.

## Optional Airflow local runtime

The Airflow profile is separate from ordinary pipeline development. It uses Airflow 3.3.2 with
Python 3.13 and LocalExecutor. Airflow metadata lives in a dedicated `airflow` database on the
existing PostgreSQL service; it does not share the warehouse database or schemas. The UI is bound
to `127.0.0.1:${AIRFLOW_PORT}` (default `8080`) and local auth is disabled for this loopback-only
development stack. If port 8080 is occupied, set `AIRFLOW_PORT=8081` in `.env`. Do not expose this
profile to a network or use it as a production deployment.

1. Ensure `.env` has PostgreSQL and AIStor credentials from `.env.example`. Generate a Fernet key
   without printing it into a committed file, then place it in the ignored `.env` as
   `AIRFLOW_FERNET_KEY`:

   ```powershell
   docker run --rm apache/airflow:3.3.2-python3.13 python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   ```

   Also set `AIRFLOW_JWT_SECRET` in `.env`. The scheduler, API server and DAG processor must share
   it, or tasks fail before they start (`Connection refused` / token errors):

   ```powershell
   python -c "import secrets; print(secrets.token_urlsafe(32))"
   ```

2. Start PostgreSQL, licensed AIStor, and the optional Airflow services. The Airflow task containers
   use Compose service addresses (`postgres` and `minio`) rather than host `127.0.0.1`:

   ```powershell
   docker compose -f docker-compose.yml -f docker-compose.object-storage.yml -f docker-compose.airflow.yml --profile airflow up -d --build
   docker compose -f docker-compose.yml -f docker-compose.object-storage.yml -f docker-compose.airflow.yml --profile airflow ps
   ```

   The Airflow metadata database is created idempotently before Airflow migrations run. PostgreSQL
   must be healthy and AIStor must have its configured license. Airflow API health is available at
   `http://127.0.0.1:${AIRFLOW_PORT}/api/v2/monitor/health`. The one-shot AIStor bucket-init service
   shows `Exited (0)` after success; Airflow, PostgreSQL, AIStor, and the DAG processor remain up.

   To run the opt-in Docker-backed runtime smoke test, set the flag in PowerShell. It starts or
   rebuilds the same stack and leaves it running; ordinary `pytest` skips this licensed-service test:

   ```powershell
   $env:PHCOL_TEST_AIRFLOW = "1"
   uv run pytest tests/integration/test_airflow_runtime.py -q
   Remove-Item Env:PHCOL_TEST_AIRFLOW
   ```

3. Open the UI at `http://127.0.0.1:<AIRFLOW_PORT>` (default <http://127.0.0.1:8080>). In this
   local-only profile, auth is disabled and every connection is an administrator. Do not bind it
   beyond loopback. Unpause `psa_cpi_monthly` to enable its monthly schedule (10th at 02:00
   `Asia/Manila`). Scheduled runs take a full current snapshot. A manual trigger also takes a full
   snapshot unless optional `start` and `end` values (`YYYY-MM`) are supplied; the existing
   application expands those bounds to whole years and remains responsible for date validation.
   To inspect a run, open `psa_cpi_monthly` in Airflow, use **Trigger** (leave the config empty for
   a full snapshot, or enter `{"start":"2026-02","end":"2026-04"}`), then open the run and each
   task's **Logs**. `ingest_psa_cpi` logs the application `run_id`; `build_dbt` runs after ingestion
   succeeds and reports the dbt result. The manual trigger contacts PSA.

4. Stop the orchestration stack while keeping database/object-storage volumes:

   ```powershell
   docker compose -f docker-compose.yml -f docker-compose.object-storage.yml -f docker-compose.airflow.yml --profile airflow down
   ```

   Airflow logs are stored in a named Docker volume. Do not use `down -v` unless intentionally
   deleting local PostgreSQL, AIStor, and Airflow state.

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

   The `.env.example` default is `PHCOL_RAW_STORAGE_BACKEND=filesystem`, which needs no license.
   To land in local AIStor instead, set `PHCOL_RAW_STORAGE_BACKEND=s3` and first complete the
   [local AIStor setup](object-storage.md), which needs an AIStor license (ADR-010).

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

## Inspect PostgreSQL with HeidiSQL

PostgreSQL runs in Docker, with its port published to the Windows host. Start it and check its
health from PowerShell:

```powershell
docker compose up -d --wait
docker compose ps
```

In HeidiSQL, create a new **PostgreSQL (TCP/IP)** session with:

| Setting | Value |
|---|---|
| Hostname / IP | `127.0.0.1` |
| Port | `POSTGRES_PORT` from `.env` (default `5432`) |
| User | `POSTGRES_USER` from `.env` (default `phcol`) |
| Password | `POSTGRES_PASSWORD` from `.env` |
| Database | `POSTGRES_DB` from `.env` (default `phcol`) |

Use the same values in `.env`; do not paste them into a committed file. `postgres` is the Docker
service name for connections from other containers. HeidiSQL runs on Windows, so it connects to
`127.0.0.1` and the published host port.

After `phcol migrate`, browse the `raw` schema for PSA and DOE data. DOE NCR current and historical
`COMMON PRICE` observations are stored in `raw.doe_ncr_observation_version`. After a dbt build, browse
`m2a_dev_staging` and `m2a_dev_marts` (or the schema prefix set by `DBT_SCHEMA`). Useful tables are
`raw.ingestion_run`, `raw.psa_cpi_observation_version`, `m2a_dev_marts.fct_cpi_monthly`,
`m2a_dev_marts.fct_cpi_annual_average`, and `m2a_dev_marts.dim_month`. dbt creates the target
schemas when it builds; the raw schema appears after migrations.

You can run a read-only check directly in HeidiSQL's query tab:

```sql
SELECT ref_year, ref_period, geography_name, commodity_name, cpi_value,
       value_status, yoy_inflation_pct
FROM m2a_dev_marts.fct_cpi_monthly
ORDER BY ref_year DESC, month_start_date DESC
LIMIT 25;
```

To stop the local database container when finished, run `docker compose stop`. Its Docker volume
persists the database; `docker compose down -v` removes that data and should only be used when you
intentionally want a clean local database.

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

Check source freshness separately from the build. The check uses only successful PSA `ingest` runs
for `psa_cpi_2018_newgeo`; successful replay and failed runs do not count. Its 45-day warning and
75-day error thresholds are adjustable starting values, not a verified PSA service-level promise.
Set `DBT_PSA_CPI_FRESHNESS_WARN_DAYS` and `DBT_PSA_CPI_FRESHNESS_ERROR_DAYS` in the shell or ignored
`.env` to override them. Adjust them if observed PSA release timing supports different thresholds.
Generate and serve the model docs to inspect descriptions and lineage:

```powershell
uv run --env-file .env dbt source freshness --project-dir dbt --profiles-dir dbt --target dev
uv run --env-file .env dbt docs generate --project-dir dbt --profiles-dir dbt --target dev
uv run --env-file .env dbt docs serve --project-dir dbt --profiles-dir dbt --target dev
```

If a source value disappears or changes to `..`, inspect `raw.quarantine` for the rejected cell.
For `value_disappeared`, M1B keeps the previous accepted observation current, so the marts continue
to show that accepted value until a valid replacement is ingested. In HeidiSQL's query tab, use:

```sql
SELECT created_at, run_id, rule, reason, source_table_id, geography_name,
       commodity_code, ref_year, ref_period, raw_record
FROM raw.quarantine
ORDER BY created_at DESC
LIMIT 50;
```

CI parses the dbt project and runs its complete build and tests through the PostgreSQL-backed
integration suite. Those tests insert deterministic synthetic rows; CI does not call PSA. Generated
dbt artifacts stay local under `dbt/target/`.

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

To rebuild an empty or restored database from a complete filesystem landing, use:

```powershell
uv run phcol replay --run-dir "C:\path\to\run-folder"
```

Replay makes no source requests. It rebuilds from a landing; it does not rewind a newer database.
For an object-store landing, pass its URI; the backend is selected from the URI scheme:

```powershell
uv run phcol replay --run-uri "s3://phcol-raw/source=psa/dataset=psa_cpi_2018_newgeo/extract_date=2026-09-29/run=..."
```

## Stop if

- The API reports `source_blocked`: stop retries and follow [source schema change](source-schema-change.md)
  for the run lookup and safe recovery steps.
- The database is not healthy or `phcol migrate` fails: resolve that before ingesting.
- A run remains `running`: its outcome is unknown; follow the recovery steps in
  [source schema change](source-schema-change.md) before deciding whether to rerun.
