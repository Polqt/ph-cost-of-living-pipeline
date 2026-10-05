---
title: Monthly CPI
description: Explore monthly PSA CPI index values and the separately calculated year-over-year rate.
---

# PSA monthly CPI

Monthly CPI values are the PSA 2018=100 index. The index is **non-additive**: compare values over time for a selected geography and commodity, and do not sum or average them across categories.

Each chart point is one mart-grain observation. The chart reducer reads the single row for its source table, geography, commodity, and month; it does not combine different series.

The YoY rate is shown separately as a percentage. It compares the current CPI with the exact same month one calendar year earlier for the same source table, geography, and commodity. A blank rate means the current or prior-year value is unavailable, missing, or not positive. The current source scope has no prior-year baseline, so YoY can be blank throughout; blank does not mean zero inflation.

An empty chart or table means there are no observations in this mart for the selected filters. It does not imply anything about PSA publication completeness.

```sql monthly_coverage
select max(month_start_date) as latest_reference_month
from fct_cpi_monthly
```

{% big_value data="monthly_coverage" value="max(latest_reference_month)" title="Latest PSA monthly reference month in this mart" /%}

This date is the first day of the represented month. A blank card means this mart has no observations. This is coverage context, not ingestion freshness, a PSA publication date, or a completeness claim.

```sql cpi_monthly
select
    source_table_id,
    month_start_date,
    geography_name,
    commodity_code,
    commodity_name,
    source_table_id || ' · ' || geography_name || ' · ' || commodity_name
        || ' (' || commodity_code || ')' as series_label,
    cpi_value,
    value_status,
    prior_year_cpi_value,
    prior_year_value_status,
    yoy_inflation_pct
from fct_cpi_monthly
```

{% range_calendar
    id="month_range"
    value_column="month_start_date"
    title="Reference month range"
/%}

{% dropdown
    id="geography_filter"
    data="cpi_monthly"
    value_column="geography_name"
    title="Geography"
    order="geography_name"
/%}

{% dropdown
    id="commodity_filter"
    data="cpi_monthly"
    value_column="commodity_code"
    label_column="commodity_name"
    title="Commodity"
    order="commodity_name"
/%}

## CPI index

{% line_chart
    data="cpi_monthly"
    x="month_start_date"
    y="max(cpi_value)"
    series="series_label"
    date_grain="month"
    filters=["month_range", "geography_filter", "commodity_filter"]
    handle_missing="gaps"
    title="Monthly CPI (2018=100)"
    subtitle="One line per source geography and commodity; values are not aggregated across series."
    y_axis_options={title="CPI index" fit_to_data=true}
/%}

## Year-over-year inflation

{% line_chart
    data="cpi_monthly"
    x="month_start_date"
    y="max(yoy_inflation_pct)"
    series="series_label"
    date_grain="month"
    filters=["month_range", "geography_filter", "commodity_filter"]
    handle_missing="gaps"
    title="Year-over-year change (%)"
    subtitle="Calculated from the exact same month in the prior year; no value is shown when the comparison is unavailable."
    y_axis_options={title="Percent" fit_to_data=true}
/%}

## Observation detail

The numeric value remains blank when `value_status` is `not_available`. A blank prior-year status indicates that the exact prior-year observation is absent from the mart.

{% table
    data="cpi_monthly"
    filters=["month_range", "geography_filter", "commodity_filter"]
    order="month_start_date desc"
    subtotals=false
    show_total_row=false
    title="Monthly CPI observations"
/%}
