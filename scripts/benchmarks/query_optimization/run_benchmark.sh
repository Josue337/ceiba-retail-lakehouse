#!/usr/bin/env bash
set -euo pipefail

runs=${1:-3}
[[ $runs =~ ^[1-9][0-9]*$ ]] || { echo "Expected a positive repetition count" >&2; exit 2; }
first_schema=${2:-benchmark_reference}
second_schema=${3:-dw}
for schema in "$first_schema" "$second_schema"; do
    [[ $schema =~ ^[a-z_][a-z0-9_]*$ ]] || { echo "Invalid benchmark schema: $schema" >&2; exit 2; }
done

docker inspect --format 'nano_cpus={{.HostConfig.NanoCpus}} cpu_quota={{.HostConfig.CpuQuota}} cpu_period={{.HostConfig.CpuPeriod}} cpuset={{.HostConfig.CpusetCpus}} memory_bytes={{.HostConfig.Memory}} network={{.HostConfig.NetworkMode}}' ceiba-dw-perf

db() {
    docker exec -i ceiba-dw-perf psql -X -v ON_ERROR_STOP=1 \
        -U ceiba_admin -d ceiba_dw_benchmark "$@"
}

db -v first_schema="$first_schema" -v second_schema="$second_schema" <<'SQL'
SELECT current_database(), version();
SHOW work_mem;
SHOW jit;
SHOW max_parallel_workers_per_gather;
DO $$
BEGIN
    IF current_database() <> 'ceiba_dw_benchmark'
       OR (SELECT count(*) FROM dw.fact_factura) <> 730000
       OR (SELECT count(*) FROM dw.fact_ventas) <> 2665000
       OR (SELECT count(*) FROM dw.fact_pagos) <> 760000
    THEN
        RAISE EXCEPTION 'Expected the full synthetic benchmark fixture';
    END IF;
END
$$;
SELECT n.nspname, p.proname, md5(pg_get_functiondef(p.oid)) AS definition_md5
FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
WHERE n.nspname IN (:'first_schema', :'second_schema')
  AND p.proname IN ('product_analytics', 'payment_analytics')
ORDER BY 1, 2;
SQL

query() {
    local schema=$1 endpoint=$2
    db -v start_date="${BENCHMARK_START_DATE:-}" -v end_date="${BENCHMARK_END_DATE:-}" \
        -v city="${BENCHMARK_CITY:-}" -v store="${BENCHMARK_STORE:-}" <<SQL
SET ROLE ceiba_api;
\\timing on
EXPLAIN (ANALYZE, BUFFERS, SETTINGS, TIMING OFF, FORMAT JSON)
SELECT pg_column_size($schema.${endpoint}_analytics(
    NULLIF(:'start_date', '')::date, NULLIF(:'end_date', '')::date,
    NULLIF(:'city', ''), NULLIF(:'store', '')
));
SQL
}

for ((run = 1; run <= runs; run++)); do
    schemas=("$first_schema" "$second_schema")
    if ((run % 2 == 0)); then schemas=("$second_schema" "$first_schema"); fi
    for schema in "${schemas[@]}"; do
        for endpoint in product payment; do
            echo "run=$run mode=individual schema=$schema endpoint=$endpoint"
            query "$schema" "$endpoint"
        done

        output=$(mktemp -d)
        query "$schema" product > "$output/product.log" &
        product_pid=$!
        query "$schema" payment > "$output/payment.log" &
        payment_pid=$!
        concurrent_failed=0
        wait "$product_pid" || concurrent_failed=1
        wait "$payment_pid" || concurrent_failed=1
        for endpoint in product payment; do
            echo "run=$run mode=concurrent schema=$schema endpoint=$endpoint"
            cat "$output/$endpoint.log"
        done
        if ((concurrent_failed)); then exit 1; fi
    done
done
