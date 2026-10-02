select
    report_period_start,
    report_period_end,
    area_label_raw,
    product_label_raw,
    measure_label_raw
from {{ ref('fct_doe_ncr_reported_prices') }}
group by
    report_period_start,
    report_period_end,
    area_label_raw,
    product_label_raw,
    measure_label_raw
having count(*) > 1
