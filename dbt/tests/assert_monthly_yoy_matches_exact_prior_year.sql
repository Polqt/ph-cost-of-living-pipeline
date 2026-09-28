with expected_yoy as (
    select
        current_observation.source_table_id,
        current_observation.geography_name,
        current_observation.commodity_code,
        current_observation.month_start_date,
        case
            when current_observation.value_status = 'available'
                and current_observation.cpi_value > 0
                and prior_observation.value_status = 'available'
                and prior_observation.cpi_value > 0
            then round(
                ((current_observation.cpi_value / prior_observation.cpi_value) - 1) * 100,
                1
            )
            else null::numeric
        end as expected_yoy_inflation_pct,
        fact.yoy_inflation_pct
    from {{ ref('stg_psa_cpi__observations') }} as current_observation
    left join {{ ref('stg_psa_cpi__observations') }} as prior_observation
        on current_observation.source_table_id = prior_observation.source_table_id
        and current_observation.geography_name = prior_observation.geography_name
        and current_observation.commodity_code = prior_observation.commodity_code
        and current_observation.month_start_date
            = (prior_observation.month_start_date + interval '1 year')::date
    inner join {{ ref('fct_cpi_monthly') }} as fact
        on current_observation.source_table_id = fact.source_table_id
        and current_observation.geography_name = fact.geography_name
        and current_observation.commodity_code = fact.commodity_code
        and current_observation.month_start_date = fact.month_start_date
    where current_observation.ref_period <> 'Ave'
)

select *
from expected_yoy
where yoy_inflation_pct is distinct from expected_yoy_inflation_pct
