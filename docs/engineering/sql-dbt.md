# SQL and dbt

Applies from M2. Layer responsibilities: [layers](../architecture/layers.md). Modeling rules: [modeling](../data/modeling.md).

## Flow

`sources` (declared on `raw`) → `staging` → `intermediate` → `marts`

- Models reference upstream only through `source()` and `ref()`, never hardcoded schema names.
- Marts never read staging of another source directly when an intermediate model exists for that logic.

## Naming

| Layer | Pattern |
|---|---|
| Staging | `stg_<source>__<dataset>` |
| Intermediate | `int_<concept>__<verb>` |
| Marts | `fct_<process>`, `dim_<entity>` |

Columns are `snake_case`. Dates end in `_date` and timestamps in `_at` (UTC). Booleans start with `is_`/`has_`.

## SQL style

- **No `SELECT *` in models.** Exception: an explicit-columns CTE at the top of a model that then selects from it. Staging lists columns explicitly, so a source schema change surfaces there.
- CTEs over nested subqueries; one CTE per logical step; final `select` from a named CTE.
- Lowercase keywords (enforced by SQLFluff if adopted; not decided).
- Explicit join types and join conditions; no implicit cross joins.
- Portable SQL where it is free (Snowflake later). Postgres-only functions are acceptable when needed. Note them.

## Tests

| Test | Where |
|---|---|
| `unique` + `not_null` | Every model's primary key |
| Combination uniqueness (`dbt_utils.unique_combination_of_columns`) | Every fact's business key / grain |
| `relationships` | Fact → dimension foreign keys |
| `accepted_values` | Low-cardinality codes (e.g. base year, series) |
| Custom/singular tests | Business rules: CPI > 0, published vs computed inflation within tolerance, no mixed base years |
| Source freshness | Every source, thresholds from its release cadence |

Default severity is `error`. A `warn` needs a comment explaining why.

## Materialization

Views for staging, tables for marts. Use incremental models only after a table is measurably slow,
which is unlikely at this volume. A full rebuild is the simplest correct revision handling.
