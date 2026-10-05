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

cleanup() {
    status=$?
    if [ "$status" -ne 0 ]; then
        docker compose --env-file "$env_file" -p "$compose_project" --profile bi logs bi-role-init bi-role-check evidence || true
    fi
    docker compose --env-file "$env_file" -p "$compose_project" --profile bi down --volumes --remove-orphans >/dev/null 2>&1 || true
    rm -f "$env_file"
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

monthly_page_status="$(curl --silent --output /dev/null --write-out '%{http_code}' --user "$basic_user:$basic_password" http://127.0.0.1:3039/psa/cpi-monthly)"
annual_page_status="$(curl --silent --output /dev/null --write-out '%{http_code}' --user "$basic_user:$basic_password" http://127.0.0.1:3039/psa/cpi-annual-average)"
test "$monthly_page_status" = 200
test "$annual_page_status" = 200

validation="$("${compose[@]}" exec -T evidence evidence validate --project /project 2>/dev/null)"
grep -q '"valid":true' <<< "$validation"
grep -q '"errorCount":0' <<< "$validation"
grep -q '"warningCount":0' <<< "$validation"

monthly_page="$repo_root/bi/pages/psa/cpi-monthly.md"
grep -Fq '{% range_calendar' "$monthly_page"
grep -Fq 'id="month_range"' "$monthly_page"
test "$(grep -Fc 'filters=["month_range", "geography_filter", "commodity_filter"]' "$monthly_page")" -eq 3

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
SQL
)"
test "$data_assertions" = $'t\nt\nt\nt\nt\nt\nt'

echo "BI Compose smoke passed: HTTP unauthenticated=$unauthenticated_status authenticated=$authenticated_status; PSA pages=$monthly_page_status/$annual_page_status; monthly range filter wired to 3 views; monthly mart rows=$query_result; filter/null checks=$data_assertions"
