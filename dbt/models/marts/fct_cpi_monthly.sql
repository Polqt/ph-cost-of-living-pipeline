with monthly_observations as (
    select
        source_table_id,
        cpi_base_year,
        geography_name,
        commodity_code,
        commodity_name,
        ref_year,
        ref_period,
        month_start_date,
        cpi_value,
        value_status,
        first_seen_run_id,
        last_seen_run_id
    from {{ ref('stg_psa_cpi__observations') }}
    where ref_period in (
        'Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun',
        'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'
    )
),

observations_with_prior_year as (
    select
        current_observation.source_table_id,
        current_observation.cpi_base_year,
        current_observation.geography_name,
        current_observation.commodity_code,
        current_observation.commodity_name,
        current_observation.ref_year,
        current_observation.ref_period,
        current_observation.month_start_date,
        current_observation.cpi_value,
        current_observation.value_status,
        prior_observation.cpi_value as prior_year_cpi_value,
        prior_observation.value_status as prior_year_value_status,
        current_observation.first_seen_run_id,
        current_observation.last_seen_run_id
    from monthly_observations as current_observation
    left join monthly_observations as prior_observation
        on current_observation.source_table_id = prior_observation.source_table_id
        and current_observation.geography_name = prior_observation.geography_name
        and current_observation.commodity_code = prior_observation.commodity_code
        and current_observation.month_start_date
            = (prior_observation.month_start_date + interval '1 year')::date
),

monthly_fact as (
    select
        observation.source_table_id,
        observation.cpi_base_year,
        observation.geography_name,
        observation.commodity_code,
        observation.commodity_name,
        observation.ref_year,
        observation.ref_period,
        observation.month_start_date,
        observation.cpi_value,
        observation.value_status,
        observation.prior_year_cpi_value,
        observation.prior_year_value_status,
        case
            when observation.value_status = 'available'
                and observation.cpi_value > 0
                and observation.prior_year_value_status = 'available'
                and observation.prior_year_cpi_value > 0
            then round(
                ((observation.cpi_value / observation.prior_year_cpi_value) - 1) * 100,
                1
            )
            else null::numeric
        end as yoy_inflation_pct,
        observation.first_seen_run_id,
        observation.last_seen_run_id
    from observations_with_prior_year as observation
    inner join {{ ref('dim_month') }} as month_dimension
        on observation.month_start_date = month_dimension.month_start_date
)

select
    source_table_id,
    cpi_base_year,
    geography_name,
    commodity_code,
    commodity_name,
    ref_year,
    ref_period,
    month_start_date,
    cpi_value,
    value_status,
    prior_year_cpi_value,
    prior_year_value_status,
    yoy_inflation_pct,
    first_seen_run_id,
    last_seen_run_id
from monthly_fact
