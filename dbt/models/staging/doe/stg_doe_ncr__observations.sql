select
    version_id,
    report_period_start,
    report_period_end,
    area_label_raw,
    product_label_raw,
    measure_label_raw,
    value as common_price,
    unit,
    value_status,
    raw_value_token,
    first_seen_run_id,
    last_seen_run_id
from {{ source('raw', 'doe_ncr_observation_version') }}
where superseded_by_run_id is null
