# Local BI service

Evidence Core serves this project locally from Docker. It connects to PostgreSQL as `phcol_bi`, a role limited to the configured dbt marts schema. The UI binds to `127.0.0.1` and uses HTTP Basic Auth; keep it local.

1. Add `BI_DB_USER`, `BI_DB_PASSWORD`, `EVIDENCE_BASIC_USER`, and `EVIDENCE_BASIC_PASSWORD` to the ignored `.env`. Use passwords distinct from the PostgreSQL owner password.
2. Copy `connection.example.yaml` to the ignored `connection.yaml`. Its `${...}` references are resolved from the container environment; do not put literal passwords in this file.
3. Apply database migrations and successfully build the dbt marts.
4. Start the optional service with `docker compose --profile bi up -d --wait evidence`. The dependency checks provision the role and verify read-only access before Evidence starts.
5. Open `http://127.0.0.1:3030` (or the configured `BI_PORT`) and sign in with the Evidence Basic Auth credentials.
6. Stop it with `docker compose --profile bi stop evidence`.

The BI role initializer grants `CONNECT`, marts-schema `USAGE`, and `SELECT` on existing and future relations created by `POSTGRES_USER`. It removes access to `raw` and the configured staging schema, and it grants no `SELECT` on relations in other application schemas. PostgreSQL may expose `USAGE` on `public` through the built-in `PUBLIC` grant; the smoke check creates a `public` table and verifies the BI role cannot read it. PostgreSQL system catalog access remains available for normal query operation. Re-run the initializer after changing `DBT_SCHEMA` or the BI role password. It requires the marts schema and `fct_cpi_monthly` to exist, so run dbt first.

To inspect role privileges directly, connect to PostgreSQL as `BI_DB_USER` and run:

```sql
SELECT current_user,
       has_schema_privilege(current_user, 'm2a_dev_marts', 'USAGE') AS can_use_marts,
       has_table_privilege(current_user, 'm2a_dev_marts.fct_cpi_monthly', 'SELECT') AS can_read_cpi,
       has_schema_privilege(current_user, 'raw', 'USAGE') AS can_use_raw,
       has_schema_privilege(current_user, 'm2a_dev_staging', 'USAGE') AS can_use_staging,
       has_schema_privilege(current_user, 'm2a_dev_marts', 'CREATE') AS can_create_in_marts;
```

With a non-default `DBT_SCHEMA`, replace the two schema names in this diagnostic query to match that target.

CI exercises the local Compose security boundary with a disposable PostgreSQL volume:

```bash
bash tests/support/bi_compose_smoke.sh
```

It migrates a disposable PostgreSQL database, loads deterministic PSA CPI and DOE NCR fixtures, builds the marts with dbt, and validates the Evidence pages against those real mart tables. It checks the page routes, Basic Auth, filter-to-view wiring, month-range/report-period and dimension-filter query results, unavailable/null values, empty filter results, read-only access, and denial of access to a `public` table. It makes no live PSA or DOE calls.
