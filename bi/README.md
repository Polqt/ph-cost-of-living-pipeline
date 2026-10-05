# Local BI service

Evidence Core serves this project locally from Docker. It connects to PostgreSQL as `phcol_bi`, a role limited to the configured dbt marts schema. The UI binds to `127.0.0.1` and uses HTTP Basic Auth; keep it local.

## Start and stop

1. Add `BI_DB_USER`, `BI_DB_PASSWORD`, `EVIDENCE_BASIC_USER`, and `EVIDENCE_BASIC_PASSWORD` to the ignored `.env`. Use passwords distinct from the PostgreSQL owner password.
2. Copy `connection.example.yaml` to the ignored `connection.yaml`. Its `${...}` references are resolved from the container environment; do not put literal passwords in this file.
3. Apply database migrations and build the local dbt marts:

   ```bash
   uv run --env-file .env phcol migrate
   uv run --env-file .env dbt build --project-dir dbt --profiles-dir dbt --target dev
   ```

4. Start the optional service. The dependency checks provision the BI role and verify its permissions before Evidence starts:

   ```bash
   docker compose --profile bi up -d --wait evidence
   ```

5. Open `http://127.0.0.1:3030` (or the configured `BI_PORT`) and sign in with the Evidence Basic Auth credentials. PSA CPI and DOE NCR are separate sections with separate grains and measures.
6. Stop the service with `docker compose --profile bi stop evidence`.

The Evidence 0.10.1 image provides `evidence validate` for project validation; the Compose smoke test runs it and starts the pinned server to verify that the pages render. The server does not expose a separate static `build` command.

## Database access

The BI role initializer grants `CONNECT`, marts-schema `USAGE`, and `SELECT` on existing and future relations created by `POSTGRES_USER`. It removes access to `raw` and the configured staging schema, grants no `SELECT` on relations in other application schemas, grants no `INSERT`/`UPDATE`/`DELETE`/`TRUNCATE`, and grants no marts-schema `CREATE`. PostgreSQL may expose `USAGE` on `public` through the built-in `PUBLIC` grant; the smoke check creates a `public` table and verifies the BI role cannot read it. PostgreSQL system catalog access remains available for normal query operation. Re-run the initializer after changing `DBT_SCHEMA` or the BI role password. It requires the marts schema and `fct_cpi_monthly` to exist, so run dbt first.

To inspect privileges directly, connect to PostgreSQL as `BI_DB_USER`. For the default `DBT_SCHEMA=m2a_dev`, run:

```sql
SELECT current_user,
       has_schema_privilege(current_user, 'm2a_dev_marts', 'USAGE') AS can_use_marts,
       has_table_privilege(current_user, 'm2a_dev_marts.fct_cpi_monthly', 'SELECT') AS can_read_cpi,
       has_schema_privilege(current_user, 'raw', 'USAGE') AS can_use_raw,
       has_schema_privilege(current_user, 'm2a_dev_staging', 'USAGE') AS can_use_staging,
       has_table_privilege(current_user, 'm2a_dev_marts.fct_cpi_monthly', 'INSERT') AS can_insert,
       has_table_privilege(current_user, 'm2a_dev_marts.fct_cpi_monthly', 'UPDATE') AS can_update,
       has_table_privilege(current_user, 'm2a_dev_marts.fct_cpi_monthly', 'DELETE') AS can_delete,
       has_table_privilege(current_user, 'm2a_dev_marts.fct_cpi_monthly', 'TRUNCATE') AS can_truncate,
       has_schema_privilege(current_user, 'm2a_dev_marts', 'CREATE') AS can_create_in_marts;
```

With another `DBT_SCHEMA`, replace the `m2a_dev` schema names to match that target.

## Empty marts

An empty coverage card is labeled by its page text as having no observations in that mart. This only describes current mart rows; it does not report ingestion freshness or source completeness. Evidence does not ingest data or run dbt. If a card or chart is empty, run the migration and dbt commands above, check the `dbt build` result, then confirm the relevant `fct_*` table has rows before starting or refreshing Evidence. An empty DOE mart can simply mean DOE observations have not yet been ingested.

## CI smoke test

```bash
bash tests/support/bi_compose_smoke.sh
```

It migrates a disposable PostgreSQL database, loads deterministic PSA CPI and DOE NCR fixtures, builds the marts with dbt, validates the pinned Evidence project, and starts the local server using the restricted role. It checks the separate landing page and page routes, Basic Auth, filter-to-view wiring, coverage summaries, month-range/report-period and dimension-filter query results, unavailable/null values, empty filter results, denial of raw/staging reads and persistent writes, and denial of access to a `public` table. It makes no live PSA or DOE calls and uses no fake database.
