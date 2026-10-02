select
    version_id,
    report_period_start,
    report_period_end
from {{ ref('fct_doe_ncr_reported_prices') }}
where report_period_end < report_period_start
