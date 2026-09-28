# Data Modeling

Principles for dbt models in staging, intermediate, and marts. Layer responsibilities: [layers](../architecture/layers.md).
SQL style and test syntax: [sql-dbt](../engineering/sql-dbt.md).

**No schema here is final.** Model definitions are written only after the source grain is VERIFIED
in [sources](sources/README.md).

## Principles

1. **Grain first.** Write the grain sentence before writing SQL. Every fact table MUST have one.
2. **One grain per table.** Never mix monthly and daily rows, or national and regional aggregates, in one fact without a discriminating key column that is part of the grain.
3. **Dimensions only where they add value.** A dimension earns its place when several facts share it (conformed) or when it carries descriptive attributes worth maintaining. Otherwise a denormalized mart is fine.
4. **Business keys are explicit.** Surrogate keys (hashed business keys via `dbt_utils.generate_surrogate_key` or similar) are for joins, not for identity.
5. **Units and bases are part of meaning.** CPI values carry `base_year`. Money carries currency. Never compare across them silently.
6. **Measures are additive, semi-additive, or non-additive, and documented as such.** Indexes and rates are non-additive, so they must never be summed.

## Candidate models (not final)

| Model | Kind | Likely grain | Depends on verifying |
|---|---|---|---|
| `dim_date` | Dimension | one row per calendar date, with month/quarter/year attributes | nothing (generated) |
| `dim_geography` | Dimension | one row per geography **per source geo-code vintage** | CPI table gives names only; map name → **PSGC** (PSA's official code) via a reference mapping per vintage; same name ≠ same area across vintages (Region VI before/after NIR) |
| `dim_commodity` | Dimension | one row per commodity code per classification (2018 codes like `01.1.1.12`; 2012 series has no codes) | PSA classification |
| `fct_cpi_monthly` | Fact | source table (⇒ base year, geo vintage) × geography × commodity × month | VERIFIED source grain; annual `Ave` rows go to a separate annual model, not this fact |
| `fct_fx_daily` | Fact | series × rate date | BSP series and grain |
| `fct_fuel_price` | Fact | product × area × period (+ brand?) | DOE, M4 |

`dim_geography` is the likely hard one. If regions were reorganized, it may need to be versioned
(SCD type 2 or effective-dated). Decide once real data is seen.

`dim_date` is the conformed dimension that makes cross-source analysis possible. Monthly facts join
on month-start date.

## Required model documentation

Every mart model's dbt YAML documents:

| Item | Example |
|---|---|
| Name | `fct_cpi_monthly` |
| Purpose | Monthly CPI index values for analysis |
| Grain | one row per geography × commodity group × month × base year |
| Primary/surrogate key | `cpi_key` (hash of business key) |
| Business key | `geography_code, commodity_code, period_month, base_year` |
| Source | `stg_psa__cpi` |
| Dimensions | `dim_date`, `dim_geography`, `dim_commodity` |
| Measures | `cpi_index` (non-additive) |
| Update strategy | incremental on `period_month`, with a revision lookback window |

The example is illustrative, not a decided schema.

## Revisions in models

Raw keeps every version (see [idempotency](../pipelines/idempotency.md)). The default is that
marts show the **latest** version of each business key. A separate snapshot or history model is
added only if an analysis needs "as first published" values.
