# Technology

A technology is added when a milestone needs it, not because it is popular.
Status: **CURRENT** · **PLANNED** · **EXPERIMENTAL** · **NOT CURRENTLY JUSTIFIED**.
Decisions that set long-lived direction get an [ADR](../decisions/README.md).

| Technology | Status | Introduce in |
|---|---|---|
| Python (+ uv, httpx, Pydantic, pytest, Ruff, mypy) | CURRENT (PSA CPI M1B complete) | M1 |
| PostgreSQL | CURRENT (local, Docker Compose; migrations only) | M1 |
| Docker Compose | CURRENT (PostgreSQL and optional local AIStor) | M1 / M3A |
| GitHub Actions (CI) | CURRENT (lint, types, tests incl. Postgres) | M1 |
| dbt Core | CURRENT (PostgreSQL analytics models) | M2A |
| MinIO AIStor | CURRENT (local license and PostgreSQL-backed integration verified; hosted CI configured) | M3A |
| Parquet | PLANNED, conditional | M3 if a consumer needs it |
| Airflow | CURRENT (optional local PSA CPI orchestration) | M3B |
| Evidence Core | CURRENT (local, pinned self-host image; read-only marts role) | M6A |
| AWS S3 | PLANNED | M6 |
| Snowflake | PLANNED, pending ADR | M6 |
| Polars | PLANNED, conditional | When a dataframe workload appears |
| PySpark / Databricks / Delta Lake | EXPERIMENTAL | M7 |
| Kafka, Hadoop/HDFS, Kubernetes, microservices | NOT CURRENTLY JUSTIFIED | Only if requirements change |

---

### Python
- **Role:** extraction, raw preservation, validation, loading to `raw`.
- **Why:** the standard DE language. httpx gives explicit timeouts, and Pydantic fits contract validation at boundaries.
- **Alternatives:** Airbyte/Meltano connectors (none are known to exist for PSA/BSP/DOE, and they hide the engineering this project exists to show); Singer taps.
- **Introduce:** M1.

### PostgreSQL
- **Role:** initial warehouse; enforces uniqueness constraints.
- **Why:** free, local, boring, first-class dbt support, and more than enough for this data volume.
- **Alternatives:** DuckDB (excellent for analytics and simpler, but weaker for concurrent writers and a less typical warehouse story); Snowflake (costs money and needs cloud from day one).
- **Introduce:** M1. **ADR recommended.**

### dbt Core
- **Role:** all SQL transformation, tests, docs, lineage, source freshness.
- **Why:** the industry-standard layering and testing tool. Portable across Postgres and Snowflake.
- **Alternatives:** hand-written SQL scripts (no lineage or tests); SQLMesh (good, but less common).
- **Introduce:** M2, once `raw` data exists to model.

### MinIO AIStor
- **Role:** local S3-compatible landing zone.
- **Why:** lets the storage code target the S3 API before cloud, so M6 becomes a configuration change.
- **Alternatives:** local filesystem (enough for M1; what we start with); LocalStack (heavier, broader than needed).
- **Introduce:** M3A, selected as the local S3-compatible service. Filesystem runs remain replayable.

### Parquet
- **Role:** columnar format for derived analytical extracts.
- **Challenge to the original design:** Parquet must **not** be the raw format, because converting it loses source fidelity. It is also not needed to load Postgres. It becomes useful when something reads files directly: the M7 Spark lab, Snowflake external stages, or an archival snapshot of `raw` tables.
- **Alternatives:** keep raw in source format and load directly (default); CSV (no types).
- **Introduce:** when a real reader exists. **ADR recommended** ("Parquet conventions").

### Airflow
- **Role:** scheduling, dependencies, retries, catchup, backfill triggering.
- **Why:** the industry-standard orchestrator. Its model of scheduling intervals maps onto period-based backfills.
- **Honest trade-off:** a handful of monthly and daily datasets could run on cron or GitHub Actions schedules. Airflow is justified here mainly as a learning objective, and it adds real operational weight (scheduler, metadata DB, webserver).
- **Alternatives:** cron; GitHub Actions scheduled workflows; Dagster (asset-centric, arguably a better fit for data platforms); Prefect.
- **Introduce:** M3B. **ADR recommended.** Details: [orchestration](../pipelines/orchestration.md).

### Evidence Core
- **Role:** local BI over the existing PSA and DOE marts, with SQL-and-Markdown pages versioned in the repository.
- **Why:** the pinned self-host image fits the optional Docker workflow and makes page/query definitions reproducible. A dedicated PostgreSQL role reads only the configured marts schema; HTTP Basic Auth and loopback binding keep the service local.
- **Alternatives:** Metabase offers interactive no-code authoring but its dashboard serialization workflow is limited to paid tiers; Superset brings a larger service stack than this owner-operated project needs.
- **Introduce:** M6A. See [ADR-011](../decisions/011-local-evidence-bi.md) and [local BI guide](../../bi/README.md).

### AWS S3
- **Role:** cloud landing zone.
- **Introduce:** M6. Same key layout as MinIO.

### Snowflake
- **Role:** cloud warehouse.
- **Why considered:** a common industry skill; separates storage and compute.
- **Honest trade-off:** no volume or performance reason exists. Justified as a portability and learning exercise only. Costs money.
- **Alternatives:** stay on managed Postgres (RDS); BigQuery; MotherDuck.
- **Introduce:** M6, after an ADR.

### Polars
- **Role:** dataframe processing where row-wise Python is awkward (e.g. reshaping wide spreadsheets).
- **Rule:** do not use it by default. Parsing a small JSON response does not need a dataframe.

### PySpark / Databricks / Delta Lake
- **Role:** learning lab on project data.
- **Why EXPERIMENTAL:** the data volume will never need distributed compute. Using them in the production path would be complexity with no benefit.
- **Introduce:** M7, isolated from the production pipeline.

### Kafka, Hadoop/HDFS, Kubernetes, microservices
- **NOT CURRENTLY JUSTIFIED.** The sources are batch publications with no streaming. The volume is small, and there is one team of one.
