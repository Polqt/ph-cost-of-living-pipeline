select
    source_table_id,
    geography_name,
    commodity_code,
    ref_year
from {{ ref('fct_cpi_annual_average') }}
group by
    source_table_id,
    geography_name,
    commodity_code,
    ref_year
having count(*) > 1
