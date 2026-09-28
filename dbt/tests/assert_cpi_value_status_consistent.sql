select
    source_table_id,
    geography_name,
    commodity_code,
    ref_year,
    ref_period,
    cpi_value,
    value_status
from {{ ref('stg_psa_cpi__observations') }}
where (value_status = 'available' and (cpi_value is null or cpi_value <= 0))
   or (value_status = 'not_available' and cpi_value is not null)
   or value_status not in ('available', 'not_available')
