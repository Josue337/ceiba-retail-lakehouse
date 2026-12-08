#!/usr/bin/env bash
set -euo pipefail

mode=${1:?expected benchmark, publication, http, or rollback}
output=${2:?expected an output directory}
mkdir -p "$output"
root=scripts/benchmarks/query_optimization

db() {
    docker exec -i ceiba-dw-perf psql -X -v ON_ERROR_STOP=1 \
        -U ceiba_admin -d ceiba_dw_benchmark "$@"
}

limits=$(docker inspect --format '{{.State.Running}} {{.HostConfig.NanoCpus}} {{.HostConfig.Memory}} {{.HostConfig.NetworkMode}}' ceiba-dw-perf)
[[ $limits == 'true 2000000000 2147483648 none' ]]
[[ $(db -Atc "SELECT current_setting('server_version_num')") == 170012 ]]

case $mode in
    benchmark)
        db < "$root/setup_monthly_benchmark.sql"
        for scope in global months partial; do
            case $scope in
                global) start= end= ;;
                months) start=2025-04-01 end=2026-05-31 ;;
                partial) start=2025-01-02 end=2025-01-20 ;;
            esac
            BENCHMARK_START_DATE=$start BENCHMARK_END_DATE=$end \
                bash "$root/run_benchmark.sh" 3 benchmark_monthly_016_reference dw \
                > "$output/016-$scope.txt"
        done
        ;;
    publication)
        {
            echo "BEGIN;"
            cat "$root/monthly_change_fixture.sql" "$root/monthly_policy_cases.sql"
            echo "ROLLBACK;"
        } | db > "$output/016-policy.txt" 2>&1
        db -Atc "SELECT temp_bytes,temp_files FROM pg_stat_database WHERE datname=current_database()" \
            > "$output/016-publication-temp.txt"
        uv run --offline python "$root/verify_monthly_publication.py" \
            > "$output/016-publication.json"
        db -Atc "SELECT temp_bytes,temp_files FROM pg_stat_database WHERE datname=current_database()" \
            >> "$output/016-publication-temp.txt"
        db < "$root/audit_monthly_016.sql" > "$output/016-storage-g2.txt"
        ;;
    http)
        version=${3:?expected 015 or 016}
        installed=$(db -Atc "SELECT to_regnamespace('dw_product_monthly') IS NOT NULL")
        if [[ $version == 016 ]]; then
            [[ $installed == t ]]
        else
            [[ $version == 015 && $installed == f ]]
        fi
        uv run --offline python -m scripts.benchmarks.query_optimization.serve_benchmark_http \
            > "$output/016-http-server.txt" 2>&1 &
        server_pid=$!
        trap 'kill "$server_pid" 2>/dev/null || true' EXIT
        ready=false
        for _ in {1..50}; do
            kill -0 "$server_pid" 2>/dev/null || break
            if grep -q 'Benchmark API listening' "$output/016-http-server.txt"; then
                ready=true
                break
            fi
            sleep 0.2
        done
        "$ready"
        uv run --offline python "$root/measure_monthly_http.py" "$version" \
            > "$output/016-http-$version.jsonl"
        ;;
    rollback)
        db < sql/rollback/016_product_monthly_aggregates.sql
        db -Atc "SELECT md5(pg_get_functiondef('dw.product_analytics(date,date,text,text)'::regprocedure)), md5(pg_get_functiondef('dw.payment_analytics(date,date,text,text)'::regprocedure))" \
            > "$output/016-after-hashes.txt"
        diff -u "$output/016-before-hashes.txt" "$output/016-after-hashes.txt"
        db -Atc "SELECT to_regnamespace('dw_product_monthly') IS NULL AND
            NOT EXISTS (SELECT FROM pg_trigger WHERE tgname LIKE 'product_monthly_%')" \
            > "$output/016-cleanup.txt"
        [[ $(cat "$output/016-cleanup.txt") == t ]]
        db -Atc "SET ROLE ceiba_api; SELECT dw.product_analytics('2026-09-01','2026-10-31',NULL,NULL)->'summary'" \
            > "$output/016-after-summary.json"
        ;;
    *)
        echo "Unknown validation mode: $mode" >&2
        exit 2
        ;;
esac
