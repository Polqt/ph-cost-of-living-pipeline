# Data Quality

What "good data" means here, where it is checked, and what happens when it isn't good.
Structural expectations of sources live in [contracts](contracts.md).

## Dimensions

| Dimension | Question | Example check |
|---|---|---|
| Completeness | Is everything expected present? | Every expected month × geography × commodity exists; `records_received` > 0 |
| Uniqueness | Is each business key present once (per version)? | DB unique constraint on raw; dbt `unique` on marts |
| Validity | Are values plausible and well-typed? | CPI > 0; FX rate within a sane band; dates parse |
| Consistency | Do related values agree? | Computed YoY inflation ≈ PSA published inflation; base years not mixed |
| Freshness | Is data as recent as the source cadence implies? | dbt source freshness; latest period vs expected release |
| Referential integrity | Do facts point at existing dimension members? | dbt `relationships` tests |

## Where validation happens

```text
source boundary  → ingestion        → warehouse           → dbt
HTTP status,       contract:          DB constraints:       tests: uniqueness,
content type,      required fields,   NOT NULL, UNIQUE,     relationships, accepted
non-empty body     types, values      CHECK where cheap     values, business rules,
                                                            freshness
```

- **Source boundary:** was this a real, complete response? Otherwise the run fails. See [ingestion](../pipelines/ingestion.md).
- **Ingestion:** does the payload match the [contract](contracts.md)? Otherwise it fails or is quarantined.
- **Warehouse:** constraints are the last line of defense against duplicates and nulls in keys. They never replace ingestion checks. They catch bugs in them.
- **dbt:** semantic and cross-dataset rules that need SQL and other tables.

Check each rule at the earliest layer that has enough context. Do not repeat the same check at every layer.

## Invalid data: fail or quarantine

Invalid records are **never silently discarded**.

| Situation | Action |
|---|---|
| Structural contract break (missing required field, changed type, unparseable payload) | **FAIL** the run. Nothing is loaded. |
| Business key missing or duplicated within one payload | **FAIL**: identity is unreliable. |
| Isolated invalid record (e.g. one non-numeric value) with an intact structure | **QUARANTINE** with a reason; load the rest. |
| Quarantined share exceeds a per-dataset threshold | **FAIL**: this is probably a structural issue in disguise. |
| dbt test failure on a mart | Build fails (`error` severity) unless a `warn` is justified in the model YAML. |

The quarantine stores the record as received, the `run_id`, the dataset, and the rule that
rejected it. Its exact form (table vs file) is an M1 decision.

For PSA CPI, `invalid_value`, `non_positive_value`, and available-to-`..` regressions are stored
in `raw.quarantine` in the same transaction as accepted observations. More than 1% of received
cells quarantined fails and rolls back the entire load. The failed run message includes per-rule
counts and up to five affected keys.

Thresholds are set per dataset in its contract once real data shows the normal noise level.

## Source freshness

dbt source freshness for PSA CPI measures time since the latest successful `ingest` run's
`finished_at`. It excludes failed runs and replay runs. The initial 45-day warning and 75-day error
thresholds are configurable starting values via `DBT_PSA_CPI_FRESHNESS_WARN_DAYS` and
`DBT_PSA_CPI_FRESHNESS_ERROR_DAYS`; they are not a promise about PSA release cadence. A pass means
the latest successful ingestion is within the configured threshold, not that PSA has or has not
published a new revision. A failed mart build is a separate signal from source freshness and can
leave the materialized marts at their previous successful build.
