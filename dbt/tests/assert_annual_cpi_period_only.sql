select
    source_table_id,
    geography_name,
    commodity_code,
    ref_year,
    ref_period
from {{ ref('fct_cpi_annual_average') }}
where ref_period <> 'Ave'
