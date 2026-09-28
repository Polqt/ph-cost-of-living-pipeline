select
    source_table_id,
    cpi_base_year,
    geography_name,
    commodity_code,
    commodity_name,
    ref_year,
    ref_period,
    cpi_value,
    value_status,
    first_seen_run_id,
    last_seen_run_id
from {{ ref('stg_psa_cpi__observations') }}
where ref_period = 'Ave'
