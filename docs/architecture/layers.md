# Layers

Each layer has one job. Putting a responsibility in a different layer needs a written justification
(in the model's docs, or an ADR if it sets a pattern).

| Layer | Where | Built by | Job | Must not |
|---|---|---|---|---|
| SOURCE | External (PSA, BSP, DOE) | — | Publish data | — (we don't control it) |
| RAW | Landing zone + warehouse `raw` schema | Python | Preserve source fidelity and ingestion metadata | Rename, derive, filter, deduplicate across runs |
| STAGING | Warehouse `staging` | dbt | Normalize naming, types, units, formats; one model per source dataset | Join across sources, apply business rules |
| INTERMEDIATE | Warehouse `intermediate` | dbt | Reusable joins, enrichment, calculations, revision resolution | Be queried by BI |
| MART | Warehouse `marts` | dbt | Consumption-oriented facts, dimensions, wide tables | Contain logic that other marts duplicate |

## RAW

- Two parts: **payload** (original bytes in the landing zone) and **records** (parsed rows in the warehouse `raw` schema).
- Columns keep source names (snake_cased only if the source names are not valid identifiers) and source values, stored as text or the loosest safe type.
- Every row carries lineage metadata. See [data-flow](data-flow.md#metadata-flow).
- Revisions are **appended** as new versions, never overwritten, so history is preserved. How to do this idempotently: [idempotency](../pipelines/idempotency.md).

## STAGING

- `stg_<source>__<dataset>`, one-to-one with a raw dataset.
- Rename to project conventions, cast types, standardize dates to period starts, map codes to readable labels only where the mapping is trivial.
- Choose the current version of each business key (latest revision) here or in intermediate. The rule is documented per dataset.
- Light, safe cleanup only (trim, casing). Anything debatable belongs in intermediate.

## INTERMEDIATE

- `int_<concept>__<verb>`, e.g. `int_cpi__rebased`, `int_fx__monthly_avg`.
- Reusable logic that more than one mart needs, or logic complex enough to deserve its own tests.
- Only create one when it has a consumer. A staging → mart path is fine when nothing is reused.

## MART

- `fct_<process>` and `dim_<entity>`, or a clearly named wide table when a star adds nothing.
- Documented grain, keys, and tests. See [modeling](../data/modeling.md).
- The only layer BI may read.
