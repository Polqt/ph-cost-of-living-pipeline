with current_observations as (
    select
        version_id,
        source_table_id,
        geography_name,
        commodity_code,
        commodity_name,
        ref_year,
        ref_period,
        value as cpi_value,
        value_status,
        first_seen_run_id,
        last_seen_run_id
    from {{ source('raw', 'psa_cpi_observation_version') }}
    where superseded_by_run_id is null
),

normalized_periods as (
    select
        version_id,
        source_table_id,
        case
            when source_table_id = '0012M4ACP22' then 2018::smallint
            else null::smallint
        end as cpi_base_year,
        geography_name,
        commodity_code,
        commodity_name,
        ref_year,
        ref_period,
        case ref_period
            when 'Jan' then 1
            when 'Feb' then 2
            when 'Mar' then 3
            when 'Apr' then 4
            when 'May' then 5
            when 'Jun' then 6
            when 'Jul' then 7
            when 'Aug' then 8
            when 'Sep' then 9
            when 'Oct' then 10
            when 'Nov' then 11
            when 'Dec' then 12
            else null
        end::smallint as month_number,
        cpi_value,
        value_status,
        first_seen_run_id,
        last_seen_run_id
    from current_observations
),

observations_with_month_start as (
    select
        version_id,
        source_table_id,
        cpi_base_year,
        geography_name,
        commodity_code,
        commodity_name,
        ref_year,
        ref_period,
        month_number,
        case
            when ref_period = 'Ave' then null::date
            else make_date(ref_year::integer, month_number::integer, 1)
        end as month_start_date,
        cpi_value,
        value_status,
        first_seen_run_id,
        last_seen_run_id
    from normalized_periods
)

select
    version_id,
    source_table_id,
    cpi_base_year,
    geography_name,
    commodity_code,
    commodity_name,
    ref_year,
    ref_period,
    month_number,
    month_start_date,
    cpi_value,
    value_status,
    first_seen_run_id,
    last_seen_run_id
from observations_with_month_start
