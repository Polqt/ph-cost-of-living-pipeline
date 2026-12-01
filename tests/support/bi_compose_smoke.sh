#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$repo_root"
uv_bin="$(command -v uv || true)"
uv_is_windows=false
if [ -z "$uv_bin" ] && command -v cmd.exe >/dev/null 2>&1 && command -v wslpath >/dev/null 2>&1; then
    windows_uv_path="$(cmd.exe /c where uv 2>/dev/null | tr -d '\r' | head -n 1 || true)"
    if [ -n "$windows_uv_path" ]; then
        uv_bin="$(wslpath -u "$windows_uv_path")"
        uv_is_windows=true
    fi
fi
if [ -z "$uv_bin" ]; then
    echo "uv is required to prepare the PostgreSQL and dbt fixtures" >&2
    exit 1
fi
scratch_dir="$repo_root/.scratch"
mkdir -p "$scratch_dir"
env_file="$(mktemp "$scratch_dir/bi-smoke.XXXXXX.env")"
compose_project="phcol-bi-smoke-${RANDOM}"
basic_user="bi-smoke"
basic_password="$(openssl rand -hex 24)"
db_password="$(openssl rand -hex 24)"
bi_password="$(openssl rand -hex 24)"
connection_file="$repo_root/bi/connection.yaml"
generated_connection=false

cleanup() {
    status=$?
    if [ "$status" -ne 0 ]; then
        docker compose --env-file "$env_file" -p "$compose_project" --profile bi logs bi-role-init bi-role-check evidence || true
    fi
    docker compose --env-file "$env_file" -p "$compose_project" --profile bi down --volumes --remove-orphans >/dev/null 2>&1 || true
    rm -f "$env_file"
    if [ "$generated_connection" = true ]; then
        rm -f "$connection_file"
    fi
    return "$status"
}
trap cleanup EXIT

cat > "$env_file" <<EOF
POSTGRES_USER=phcol
POSTGRES_PASSWORD=$db_password
POSTGRES_DB=phcol
POSTGRES_PORT=55439
PHCOL_DATABASE_URL=postgresql://phcol:$db_password@127.0.0.1:55439/phcol
DBT_SCHEMA=m2a_ci
BI_DB_USER=phcol_bi
BI_DB_PASSWORD=$bi_password
EVIDENCE_BASIC_USER=$basic_user
EVIDENCE_BASIC_PASSWORD=$basic_password
BI_PORT=3039
EOF
uv_env_file="$env_file"
if [ "$uv_is_windows" = true ]; then
    uv_env_file="$(wslpath -m "$env_file")"
fi

compose=(docker compose --env-file "$env_file" -p "$compose_project" --profile bi)
if [ ! -e "$connection_file" ] && [ ! -L "$connection_file" ]; then
    generated_connection=true
    cp "$repo_root/bi/connection.example.yaml" "$connection_file"
fi
# Assert source boundaries and coverage labels before launching the integration stack.
grep -Fq 'PSA CPI' "$repo_root/bi/pages/index.md"
grep -Fq 'DOE NCR' "$repo_root/bi/pages/index.md"
grep -Fq 'different grains, measures, and units' "$repo_root/bi/pages/index.md"
grep -Fq 'latest_reference_month' "$repo_root/bi/pages/PSA/cpi-monthly.md"
grep -Fq 'Latest PSA monthly reference month in this mart' "$repo_root/bi/pages/PSA/cpi-monthly.md"
grep -Fq 'latest_reference_year' "$repo_root/bi/pages/PSA/cpi-annual-average.md"
grep -Fq 'Latest PSA annual reference year in this mart' "$repo_root/bi/pages/PSA/cpi-annual-average.md"
grep -Fq 'latest_report_period_end' "$repo_root/bi/pages/DOE/ncr-prices.md"
grep -Fq 'Latest DOE report-period end in this mart' "$repo_root/bi/pages/DOE/ncr-prices.md"
"${compose[@]}" up -d --wait postgres
"$uv_bin" run --env-file "$uv_env_file" phcol migrate
"${compose[@]}" exec -T postgres psql -v ON_ERROR_STOP=1 -U phcol -d phcol <<'SQL'
INSERT INTO raw.ingestion_run (run_id, dataset, mode, status, finished_at) VALUES
    ('00000000-0000-0000-0000-000000000001', 'psa_cpi_2018_newgeo', 'ingest', 'succeeded', now()),
    ('00000000-0000-0000-0000-000000000002', 'psa_cpi_2018_newgeo', 'ingest', 'succeeded', now());
INSERT INTO raw.psa_cpi_observation_version (
    source_table_id, geography_name, commodity_code, ref_year, ref_period,
    value, value_status, raw_value, geography_label_raw, commodity_label_raw,
    commodity_name, first_seen_run_id, last_seen_run_id
) VALUES
    ('0012M4ACP22', 'PHILIPPINES', '0', 2025, 'Dec', 100, 'available', '100', 'PHILIPPINES', '0 - ALL ITEMS', 'ALL ITEMS', '00000000-0000-0000-0000-000000000001', '00000000-0000-0000-0000-000000000001'),
    ('0012M4ACP22', 'PHILIPPINES', '0', 2026, 'Jan', NULL, 'not_available', '..', 'PHILIPPINES', '0 - ALL ITEMS', 'ALL ITEMS', '00000000-0000-0000-0000-000000000002', '00000000-0000-0000-0000-000000000002'),
    ('0012M4ACP22', 'PHILIPPINES', '0', 2026, 'Dec', 110, 'available', '110', 'PHILIPPINES', '0 - ALL ITEMS', 'ALL ITEMS', '00000000-0000-0000-0000-000000000002', '00000000-0000-0000-0000-000000000002'),
    ('0012M4ACP22', 'PHILIPPINES', '1', 2026, 'Jan', 115, 'available', '115', 'PHILIPPINES', '1 - FOOD', 'FOOD', '00000000-0000-0000-0000-000000000002', '00000000-0000-0000-0000-000000000002'),
    ('0012M4ACP22', 'NCR', '0', 2026, 'Jan', 112, 'available', '112', 'NCR', '0 - ALL ITEMS', 'ALL ITEMS', '00000000-0000-0000-0000-000000000002', '00000000-0000-0000-0000-000000000002'),
    ('0012M4ACP22', 'PHILIPPINES', '0', 2024, 'Ave', 105, 'available', '105', 'PHILIPPINES', '0 - ALL ITEMS', 'ALL ITEMS', '00000000-0000-0000-0000-000000000001', '00000000-0000-0000-0000-000000000001'),
    ('0012M4ACP22', 'PHILIPPINES', '0', 2025, 'Ave', 110, 'available', '110', 'PHILIPPINES', '0 - ALL ITEMS', 'ALL ITEMS', '00000000-0000-0000-0000-000000000002', '00000000-0000-0000-0000-000000000002'),
    ('0012M4ACP22', 'PHILIPPINES', '1', 2025, 'Ave', NULL, 'not_available', '..', 'PHILIPPINES', '1 - FOOD', 'FOOD', '00000000-0000-0000-0000-000000000002', '00000000-0000-0000-0000-000000000002');
INSERT INTO raw.ingestion_run (run_id, dataset, mode, status, finished_at)
VALUES ('00000000-0000-0000-0000-000000000003', 'doe_ncr_retail_pump_prices', 'ingest', 'succeeded', now());
INSERT INTO raw.doe_ncr_observation_version (
    report_period_start, report_period_end, area_label_raw, product_label_raw,
    measure_label_raw, value, unit, value_status, raw_value_token,
    first_seen_run_id, last_seen_run_id
) VALUES
    ('2026-07-28', '2026-08-03', 'Taguig Cty', 'DIESEL PLUS', 'COMMON PRICE', 70.00, 'PHP/liter', 'available', '70.00', '00000000-0000-0000-0000-000000000003', '00000000-0000-0000-0000-000000000003'),
    ('2026-07-28', '2026-08-03', 'Manila', 'RON 95', 'COMMON PRICE', 65.00, 'PHP/liter', 'available', '65.00', '00000000-0000-0000-0000-000000000003', '00000000-0000-0000-0000-000000000003'),
    ('2026-07-28', '2026-08-03', 'Quezon City', 'KEROSENE', 'COMMON PRICE', NULL, 'PHP/liter', 'not_available', '#N/A', '00000000-0000-0000-0000-000000000003', '00000000-0000-0000-0000-000000000003');
SQL
"$uv_bin" run --env-file "$uv_env_file" dbt build --project-dir dbt --profiles-dir dbt --target ci
"${compose[@]}" exec -T postgres psql -v ON_ERROR_STOP=1 -U phcol -d phcol <<'SQL'
CREATE TABLE public.bi_smoke_private (probe integer NOT NULL);
INSERT INTO public.bi_smoke_private VALUES (99);
SQL

"${compose[@]}" up -d --wait

unauthenticated_status="$(curl --silent --output /dev/null --write-out '%{http_code}' http://127.0.0.1:3039/)"
authenticated_status="$(curl --silent --output /dev/null --write-out '%{http_code}' --user "$basic_user:$basic_password" http://127.0.0.1:3039/)"
test "$unauthenticated_status" = 401
test "$authenticated_status" = 200

monthly_page_status="$(curl --silent --output /dev/null --write-out '%{http_code}' --user "$basic_user:$basic_password" http://127.0.0.1:3039/PSA/cpi-monthly)"
annual_page_status="$(curl --silent --output /dev/null --write-out '%{http_code}' --user "$basic_user:$basic_password" http://127.0.0.1:3039/PSA/cpi-annual-average)"
doe_page_status="$(curl --silent --output /dev/null --write-out '%{http_code}' --user "$basic_user:$basic_password" http://127.0.0.1:3039/DOE/ncr-prices)"
test "$monthly_page_status" = 200
test "$annual_page_status" = 200
test "$doe_page_status" = 200
monthly_page_html="$(curl --silent --user "$basic_user:$basic_password" http://127.0.0.1:3039/PSA/cpi-monthly)"
annual_page_html="$(curl --silent --user "$basic_user:$basic_password" http://127.0.0.1:3039/PSA/cpi-annual-average)"
doe_page_html="$(curl --silent --user "$basic_user:$basic_password" http://127.0.0.1:3039/DOE/ncr-prices)"
grep -Fq 'Latest PSA monthly reference month in this mart' <<< "$monthly_page_html"
grep -Fq 'Latest PSA annual reference year in this mart' <<< "$annual_page_html"
grep -Fq 'Latest DOE report-period end in this mart' <<< "$doe_page_html"

validation="$("${compose[@]}" exec -T evidence evidence validate --project /project 2>/dev/null)"
grep -q '"valid":true' <<< "$validation"
grep -q '"errorCount":0' <<< "$validation"
grep -q '"warningCount":0' <<< "$validation"

grep -Fq 'uv run --env-file .env dbt build --project-dir dbt --profiles-dir dbt --target dev' "$repo_root/bi/README.md"
grep -Fq 'empty coverage card' "$repo_root/bi/README.md"

monthly_page="$repo_root/bi/pages/PSA/cpi-monthly.md"
grep -Fq '{% range_calendar' "$monthly_page"
grep -Fq 'id="month_range"' "$monthly_page"
test "$(grep -Fc 'filters=["month_range", "geography_filter", "commodity_filter"]' "$monthly_page")" -eq 3

doe_page="$repo_root/bi/pages/DOE/ncr-prices.md"
grep -Fq '{% range_calendar' "$doe_page"
grep -Fq 'id="report_period_filter"' "$doe_page"
test "$(grep -Fc 'filters=["report_period_filter", "area_filter", "product_filter"]' "$doe_page")" -eq 1
grep -Fq 'An empty result means no observations match this mart and the selected filters' "$doe_page"
grep -Fq 'multi-day periods remain intact and are not expanded into daily prices' "$doe_page"

query_result="$("${compose[@]}" run --rm --no-deps \
    -e "PGPASSWORD=$bi_password" \
    --entrypoint psql bi-role-check \
    -h postgres -U phcol_bi -d phcol -Atc \
    'SELECT count(*) FROM m2a_ci_marts.fct_cpi_monthly')"
test "$query_result" = 5

data_assertions="$("${compose[@]}" run --rm --no-deps \
    -e "PGPASSWORD=$bi_password" \
    --entrypoint psql bi-role-check \
    -h postgres -U phcol_bi -d phcol -At <<'SQL'
SELECT count(*) = 1 FROM m2a_ci_marts.fct_cpi_monthly WHERE geography_name = 'PHILIPPINES' AND commodity_code = '0' AND month_start_date = DATE '2026-12-01' AND yoy_inflation_pct = 10.0;
SELECT count(*) = 1 FROM m2a_ci_marts.fct_cpi_monthly WHERE geography_name = 'PHILIPPINES' AND commodity_code = '0' AND month_start_date BETWEEN DATE '2026-12-01' AND DATE '2026-12-31' AND cpi_value = 110;
SELECT cpi_value IS NULL AND value_status = 'not_available' AND yoy_inflation_pct IS NULL FROM m2a_ci_marts.fct_cpi_monthly WHERE geography_name = 'PHILIPPINES' AND commodity_code = '0' AND month_start_date = DATE '2026-01-01';
SELECT count(*) = 0 FROM m2a_ci_marts.fct_cpi_monthly WHERE geography_name = 'CEBU' AND commodity_code = '0';
SELECT count(*) = 1 FROM m2a_ci_marts.fct_cpi_annual_average WHERE geography_name = 'PHILIPPINES' AND commodity_code = '0' AND ref_year = 2025;
SELECT count(*) = 0 FROM m2a_ci_marts.fct_cpi_annual_average WHERE geography_name = 'PHILIPPINES' AND commodity_code = '0' AND ref_year = 2023;
SELECT cpi_value IS NULL AND value_status = 'not_available' FROM m2a_ci_marts.fct_cpi_annual_average WHERE commodity_code = '1' AND ref_year = 2025;
SELECT coalesce(to_char(max(month_start_date), 'YYYY-MM'), 'No observations in mart') = '2026-12' FROM m2a_ci_marts.fct_cpi_monthly;
SELECT coalesce(max(ref_year)::text, 'No observations in mart') = '2025' FROM m2a_ci_marts.fct_cpi_annual_average;
SQL
)"
test "$data_assertions" = $'t\nt\nt\nt\nt\nt\nt\nt\nt'

doe_query_result="$("${compose[@]}" run --rm --no-deps \
    -e "PGPASSWORD=$bi_password" \
    --entrypoint psql bi-role-check \
    -h postgres -U phcol_bi -d phcol -At <<'SQL'
SELECT count(*) = 3 FROM m2a_ci_marts.fct_doe_ncr_reported_prices;
SELECT report_period_start = DATE '2026-07-28' AND report_period_end = DATE '2026-08-03' AND area_label_raw = 'Taguig Cty' AND product_label_raw = 'DIESEL PLUS' AND common_price = 70.00 AND unit = 'PHP/liter' FROM m2a_ci_marts.fct_doe_ncr_reported_prices WHERE report_period_start BETWEEN DATE '2026-07-27' AND DATE '2026-07-29' AND area_label_raw = 'Taguig Cty' AND product_label_raw = 'DIESEL PLUS';
SELECT count(*) = 0 FROM m2a_ci_marts.fct_doe_ncr_reported_prices WHERE report_period_start BETWEEN DATE '2026-08-01' AND DATE '2026-08-31';
SELECT common_price IS NULL AND value_status = 'not_available' AND raw_value_token = '#N/A' AND report_period_start = DATE '2026-07-28' AND report_period_end = DATE '2026-08-03' FROM m2a_ci_marts.fct_doe_ncr_reported_prices WHERE area_label_raw = 'Quezon City' AND product_label_raw = 'KEROSENE';
SELECT count(*) = 0 FROM m2a_ci_marts.fct_doe_ncr_reported_prices WHERE area_label_raw = 'Cebu City';
SELECT count(*) = 0 FROM m2a_ci_marts.fct_doe_ncr_reported_prices WHERE area_label_raw = 'Taguig Cty' AND product_label_raw = 'KEROSENE';
SELECT coalesce(to_char(max(report_period_end), 'YYYY-MM-DD'), 'No observations in mart') = '2026-08-03' FROM m2a_ci_marts.fct_doe_ncr_reported_prices;
SQL
)"
test "$doe_query_result" = $'t\nt\nt\nt\nt\nt\nt'

echo "BI Compose smoke passed: HTTP unauthenticated=$unauthenticated_status authenticated=$authenticated_status; PSA/DOE pages=$monthly_page_status/$annual_page_status/$doe_page_status; monthly range filter wired to 3 views; DOE report-period filters wired to 1 view; mart rows=$query_result/$doe_query_result"
