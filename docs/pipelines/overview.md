# Pipelines Overview

Lifecycle of every dataset:

**EXTRACT → PRESERVE → VALIDATE → LOAD → TRANSFORM → TEST → SERVE**

## Who owns what

| Stage | Owner | Detail doc |
|---|---|---|
| EXTRACT: call the source for a dataset and period | Python | [ingestion](ingestion.md) |
| PRESERVE: write raw bytes and metadata to the landing zone | Python + object storage (filesystem in M1) | [data-flow](../architecture/data-flow.md) |
| VALIDATE: enforce the contract; quarantine or fail | Python | [contracts](../data/contracts.md), [quality](../data/quality.md) |
| LOAD: idempotent, transactional write to `raw` | Python + PostgreSQL constraints | [idempotency](idempotency.md) |
| TRANSFORM: staging → intermediate → marts | dbt | [layers](../architecture/layers.md), [modeling](../data/modeling.md) |
| TEST: SQL data tests, source freshness | dbt | [sql-dbt](../engineering/sql-dbt.md) |
| SERVE: read marts | Metabase / SQL | — |
| SCHEDULE, RETRY, RANGE TRIGGER | Airflow for PSA CPI (M3B); CLI remains available | [orchestration](orchestration.md), [backfills](backfills.md) |

- **Python** owns everything from the network to the `raw` schema. It contains no business logic.
- **PostgreSQL** enforces invariants: uniqueness, not-null keys. It is a participant, not a passive bucket.
- **dbt** owns every schema after `raw`.
- **Object storage** holds immutable payloads, which makes replay possible without the source.
- **Airflow** decides *when* and *with which parameters*. Never *how*.

## One entry point per dataset

Every run, whether incremental, backfill, or rerun, is the same call:

```text
ingest(dataset, start, end)   # period bounds; exact semantics defined per dataset in M1
```

Incremental loading just computes `start`/`end` from the watermark. See [incremental-loading](incremental-loading.md).
