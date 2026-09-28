{{ config(materialized='view') }}

with month_bounds as (
    select
        min(month_start_date) as first_month,
        max(month_start_date) as last_month
    from {{ ref('stg_psa_cpi__observations') }}
    where ref_period <> 'Ave'
),

calendar_months as (
    select generated.month_start_date::date as month_start_date
    from month_bounds
    cross join lateral generate_series(
        first_month,
        last_month,
        interval '1 month'
    ) as generated(month_start_date)
    where first_month is not null
      and last_month is not null
)

select
    month_start_date,
    extract(year from month_start_date)::smallint as year_number,
    extract(month from month_start_date)::smallint as month_number,
    to_char(month_start_date, 'FMMonth') as month_name,
    extract(quarter from month_start_date)::smallint as quarter_number,
    (month_start_date + interval '1 month' - interval '1 day')::date as month_end_date
from calendar_months
