select
    source_table_id,
    geography_name,
    commodity_code,
    ref_year,
    ref_period
from {{ ref('stg_psa_cpi__observations') }}
group by
    source_table_id,
    geography_name,
    commodity_code,
    ref_year,
    ref_period
having count(*) > 1
