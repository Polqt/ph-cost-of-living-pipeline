select
    source_table_id,
    geography_name,
    commodity_code,
    month_start_date
from {{ ref('fct_cpi_monthly') }}
group by
    source_table_id,
    geography_name,
    commodity_code,
    month_start_date
having count(*) > 1
