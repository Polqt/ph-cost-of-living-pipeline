select
    version_id,
    value_status,
    common_price
from {{ ref('fct_doe_ncr_reported_prices') }}
where value_status is null
   or value_status not in ('available', 'not_available')
   or (value_status = 'available' and (common_price is null or common_price <= 0))
   or (value_status = 'not_available' and common_price is not null)
