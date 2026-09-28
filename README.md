# ph-cost-of-living-pipeline

A data engineering project for Philippine cost-of-living data: collect, preserve, validate,
transform, model, and eventually serve official economic statistics.

The point is to engineer **reliable pipelines**: raw preservation, source contracts, idempotent
loads, first-class backfills, data quality, and observability. It is not meant to be a one-shot
API → dataframe → dashboard script.

## Questions this platform should eventually answer

- How is the cost of living changing in the Philippines?
- How are CPI and inflation changing, and how do they differ across regions?
- How is PHP performing against USD?
- How are gasoline and diesel prices changing?
- How do fuel prices, exchange rates, CPI, and commodity prices move relative to one another?

## Data sources

| Source | Data | Status |
|---|---|---|
| Philippine Statistics Authority (PSA) | CPI, inflation, possibly retail prices | PLANNED (M1): access method not yet verified |
| Bangko Sentral ng Pilipinas (BSP) | USD/PHP exchange rates | PLANNED (M2): access method not yet verified |
| Department of Energy (DOE) | Gasoline, diesel, kerosene prices | PLANNED (M4): access method not yet verified |

None of these sources' endpoints, schemas, or update behavior has been verified yet.
See [docs/data/sources/](docs/data/sources/README.md).

## Status

**M1B: PSA CPI vertical slice, in progress.** M0 (foundation) and M1A (PSA source verification)
are done. Only rows marked CURRENT below work today.

| Component | Status |
|---|---|
| Documentation, standards, roadmap | CURRENT |
| Python project, local PostgreSQL (Docker Compose), migrations, CI | CURRENT |
| PSA CPI ingestion | IN PROGRESS (M1B) |
| dbt | PLANNED |
| MinIO / S3 raw storage, Airflow, Metabase, Snowflake | PLANNED |
| PySpark, Databricks, Delta Lake | EXPERIMENTAL (learning lab) |
| Kafka, Kubernetes, Hadoop, microservices | NOT CURRENTLY JUSTIFIED |

## Target architecture

```mermaid
flowchart LR
    S[PSA / BSP / DOE] --> I[Python ingestion]
    I --> R[(Raw landing<br/>original bytes + metadata)]
    R --> V[Validation / contracts]
    V --> W[(Warehouse raw schema<br/>PostgreSQL)]
    V -. rejects .-> Q[(Quarantine)]
    W --> D[dbt: staging → intermediate → marts]
    D --> B[BI: Metabase]
    O[Airflow, later] -.orchestrates.-> I
    O -.-> D
```

Details: [architecture overview](docs/architecture/overview.md), [data flow](docs/architecture/data-flow.md).

## Technology direction

Python 3.13 · uv · httpx · Pydantic · PostgreSQL · dbt Core · Docker Compose · pytest · Ruff · mypy ·
GitHub Actions. MinIO/S3, Airflow, Metabase, and Snowflake follow when a milestone justifies them.
Rationale and introduction triggers: [technology](docs/architecture/technology.md).

## Roadmap

| | Milestone |
|---|---|
| M0 | Repository and engineering foundation ✓ |
| M1 | PSA CPI vertical slice: extract → preserve → validate → PostgreSQL raw ← **current** |
| M2 | dbt modeling + BSP exchange rates + data quality |
| M3 | Object storage (MinIO) + Airflow orchestration |
| M4 | DOE fuel prices + cross-source marts |
| M5 | Metabase / BI |
| M6 | AWS S3 + Snowflake + deployment |
| M7 | PySpark / Databricks / Delta Lake lab |

Scope and exit criteria: [roadmap](docs/project/roadmap.md).

## Documentation map

| Area | Purpose |
|---|---|
| [AGENTS.md](AGENTS.md) / [CLAUDE.md](CLAUDE.md) | How coding agents work in this repo |
| [docs/project/](docs/project/overview.md) | Why: overview, [requirements](docs/project/requirements.md), [roadmap](docs/project/roadmap.md), [glossary](docs/project/glossary.md) |
| [docs/architecture/](docs/architecture/overview.md) | What: components, [data flow](docs/architecture/data-flow.md), [layers](docs/architecture/layers.md), [technology](docs/architecture/technology.md) |
| [docs/data/](docs/data/sources/README.md) | Sources, [modeling](docs/data/modeling.md), [quality](docs/data/quality.md), [contracts](docs/data/contracts.md) |
| [docs/pipelines/](docs/pipelines/overview.md) | How data moves: [ingestion](docs/pipelines/ingestion.md), [incremental loading](docs/pipelines/incremental-loading.md), [idempotency](docs/pipelines/idempotency.md), [backfills](docs/pipelines/backfills.md), [orchestration](docs/pipelines/orchestration.md) |
| [docs/engineering/](docs/engineering/standards.md) | How code is written: [python](docs/engineering/python.md), [SQL/dbt](docs/engineering/sql-dbt.md), [testing](docs/engineering/testing.md), [observability](docs/engineering/observability.md), [security](docs/engineering/security.md), [git](docs/engineering/git.md) |
| [docs/decisions/](docs/decisions/README.md) | Architecture Decision Records |
| [docs/runbooks/](docs/runbooks/README.md) | Operational procedures (none yet) |

## Getting started

Requires [uv](https://docs.astral.sh/uv/) and Docker. Ingestion is still being built (M1B); today
you can set up the database:

```bash
cp .env.example .env        # then replace the placeholder passwords
docker compose up -d --wait
uv run phcol migrate
uv run pytest               # integration tests need PHCOL_TEST_DATABASE_URL (see .env.example)
```

A full local-development runbook arrives at the end of M1B.
