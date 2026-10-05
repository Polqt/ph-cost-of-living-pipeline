---
title: NCR fuel prices
description: Explore DOE NCR source-reported COMMON PRICE observations by report period, locality, and product.
---

# DOE NCR reported fuel prices

Each row is one DOE NCR report-period observation. The original report start and end dates are shown together; multi-day periods remain intact and are not expanded into daily prices. The date filter selects by **report start date**.

`COMMON PRICE` is the measure label published by DOE, shown in PHP/liter. It is **non-additive**. DOE's calculation or selection method is unknown, so values are not averaged across reports, products, or areas.

`Unavailable` observations retain a blank price, their source status, and the original value token when present. Blank does not mean zero, and no prior price is carried forward. An empty result means no observations match this mart and the selected filters; it does not establish whether DOE published a report.

```sql doe_coverage
select max(report_period_end) as latest_report_period_end
from fct_doe_ncr_reported_prices
```

{% big_value data="doe_coverage" value="max(latest_report_period_end)" title="Latest DOE report-period end in this mart" /%}

A blank card means this mart has no observations. This is coverage context, not ingestion freshness, a DOE publication date, or a completeness claim.

```sql doe_ncr_prices
select
    report_period_start,
    report_period_end,
    area_label_raw,
    product_label_raw,
    measure_label_raw,
    common_price,
    unit,
    value_status,
    case
        when value_status = 'not_available' then 'Unavailable'
        else 'Available'
    end as availability_label,
    raw_value_token
from fct_doe_ncr_reported_prices
```

{% range_calendar
    id="report_period_filter"
    value_column="report_period_start"
    title="Report start date range"
/%}

{% dropdown
    id="area_filter"
    data="doe_ncr_prices"
    value_column="area_label_raw"
    title="DOE locality (source label)"
    order="area_label_raw"
/%}

{% dropdown
    id="product_filter"
    data="doe_ncr_prices"
    value_column="product_label_raw"
    title="DOE product or grade (source label)"
    order="product_label_raw"
/%}

## Report observations

{% table
    data="doe_ncr_prices"
    filters=["report_period_filter", "area_filter", "product_filter"]
    order="report_period_start desc, area_label_raw, product_label_raw"
    subtotals=false
    show_total_row=false
    title="DOE NCR COMMON PRICE report observations"
/%}
