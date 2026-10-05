---
title: Annual-average CPI
description: Explore PSA-published annual Ave CPI observations.
---

# PSA annual-average CPI (`Ave`)

These rows are the PSA-published annual `Ave` observations from the annual-average mart. They are **not months** and are not recalculated from monthly CPI. CPI is a non-additive 2018=100 index; do not sum or average values across geographies or commodities.

Each chart point is one mart-grain observation for a source table, geography, commodity, and reference year; distinct series are not combined.

An empty chart or table means there are no observations in this mart for the selected filters. It does not imply anything about PSA publication completeness. An unavailable observation remains `NULL` with its status; it is never displayed as zero.

```sql annual_coverage
select max(ref_year) as latest_reference_year
from fct_cpi_annual_average
```

{% big_value data="annual_coverage" value="max(latest_reference_year)" title="Latest PSA annual reference year in this mart" /%}

A blank card means this mart has no observations. This is coverage context, not ingestion freshness, a PSA publication date, or a completeness claim.

```sql cpi_annual_average
select
    source_table_id,
    ref_year,
    geography_name,
    commodity_code,
    commodity_name,
    source_table_id || ' · ' || geography_name || ' · ' || commodity_name
        || ' (' || commodity_code || ')' as series_label,
    cpi_value,
    value_status
from fct_cpi_annual_average
```

{% dropdown
    id="year_filter"
    data="cpi_annual_average"
    value_column="ref_year"
    title="Reference year"
    order="ref_year desc"
/%}

{% dropdown
    id="geography_filter"
    data="cpi_annual_average"
    value_column="geography_name"
    title="Geography"
    order="geography_name"
/%}

{% dropdown
    id="commodity_filter"
    data="cpi_annual_average"
    value_column="commodity_code"
    label_column="commodity_name"
    title="Commodity"
    order="commodity_name"
/%}

{% line_chart
    data="cpi_annual_average"
    x="ref_year"
    y="max(cpi_value)"
    series="series_label"
    filters=["year_filter", "geography_filter", "commodity_filter"]
    handle_missing="gaps"
    title="PSA-published annual-average CPI (`Ave`)"
    subtitle="Annual reference year; source-published value, not derived from monthly rows."
    y_axis_options={title="CPI index (2018=100)" fit_to_data=true}
/%}

## Observation detail

{% table
    data="cpi_annual_average"
    filters=["year_filter", "geography_filter", "commodity_filter"]
    order="ref_year desc"
    subtotals=false
    show_total_row=false
    title="PSA annual-average observations"
/%}
