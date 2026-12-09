#!/usr/bin/env bash
set -euo pipefail
umask 077

cd "$(dirname "${BASH_SOURCE[0]}")/../../.."
root=scripts/benchmarks/query_optimization
mode=${1:?expected baseline, candidate, plans, verify or repeat}
output=${2:?expected an output directory}
mkdir -p "$output"

db() {
    docker exec -i -u postgres ceiba-dw-perf psql -X -h /var/run/postgresql \
        -U ceiba_admin -d ceiba_dw_monthly_017 -v ON_ERROR_STOP=1 "$@"
}

limits=$(docker inspect --format '{{.State.Running}} {{.HostConfig.NanoCpus}} {{.HostConfig.Memory}} {{.HostConfig.NetworkMode}}' ceiba-dw-perf)
[[ $limits == 'true 2000000000 2147483648 none' ]]
identity=$(db -Atc "SELECT current_database(), current_setting('server_version_num'),
    current_setting('work_mem'), current_setting('shared_buffers'),
    current_setting('maintenance_work_mem'), current_setting('max_parallel_workers_per_gather'),
    current_setting('temp_file_limit'), current_setting('temp_tablespaces')")
[[ $identity == 'ceiba_dw_monthly_017|170012|4MB|128MB|64MB|2|-1|' ]]
contract="SELECT oid,pg_get_userbyid(proowner),proacl,prosecdef,proconfig,md5(pg_get_functiondef(oid))
    FROM pg_proc WHERE oid='dw_product_monthly.refresh_generation(bigint,text)'::regprocedure"
baseline_contract='17609|ceiba_admin|{ceiba_admin=X/ceiba_admin,ceiba_etl=X/ceiba_admin}|t|{"search_path=pg_catalog, pg_temp"}|3b5a5dd5fddaae991f9fe2c4ab4f2f38'

stats() {
    db -Atc "SELECT temp_bytes,temp_files FROM pg_stat_database WHERE datname=current_database()"
}

measure() {
    local version=$1
    local samples="$output/$version-samples.csv"
    db -Atc "SELECT count(*) FROM pg_stat_activity
        WHERE backend_type='client backend' AND pid<>pg_backend_pid()" \
        > "$output/$version-other-clients.txt"
    [[ $(cat "$output/$version-other-clients.txt") == 0 ]]
    stats > "$output/$version-stats.txt"
    {
        for _ in {1..100}; do
            if [[ -s $samples ]] && [[ $(wc -l < "$samples") -ge 2 ]]; then
                break
            fi
            sleep 0.05
        done
        [[ -s $samples && $(wc -l < "$samples") -ge 2 ]]
        db > "$output/$version-refresh.txt" 2>&1 <<'SQL'
BEGIN;
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM dw.etl_gold_current WHERE singleton AND generation=1)
       OR EXISTS (SELECT FROM dw_product_monthly.monthly)
       OR EXISTS (SELECT FROM dw_product_monthly.current)
       OR NOT EXISTS (SELECT FROM dw_product_monthly.dirty
           WHERE singleton AND NOT full_rebuild AND cardinality(months)=0) THEN
        RAISE EXCEPTION 'Expected empty G1 aggregate state';
    END IF;
END
$$;
SELECT source_fingerprint AS fingerprint
FROM dw.etl_gold_current WHERE singleton AND generation=1 \gset
SET LOCAL ROLE ceiba_etl;
\timing on
SELECT dw_product_monthly.refresh_generation(1, :'fingerprint') AS refresh \gset
\timing off
RESET ROLE;
\echo :refresh
SELECT :'refresh'::jsonb @> jsonb_build_object('status','rebuilt','generation',1,
    'months_rebuilt',(SELECT count(*) FROM dw_product_monthly.monthly WHERE grain=7),'rows',(SELECT count(*) FROM dw_product_monthly.monthly))
    AND EXISTS (SELECT FROM dw_product_monthly.monthly WHERE grain=7)
    AND dw_product_monthly.can_serve(NULL,NULL,NULL,NULL) AS initialized \gset
\if :initialized
\else
DO $$ BEGIN RAISE EXCEPTION 'G1 initialization failed'; END $$;
\endif
COMMIT;
SQL
        sleep 0.15
    } | bash "$root/monitor_monthly_temp.sh" until-eof 300 > "$samples"
    stats >> "$output/$version-stats.txt"
    db -Atc "SELECT relname,pg_total_relation_size(oid) FROM pg_class
        WHERE relnamespace='dw_product_monthly'::regnamespace
          AND relname IN ('monthly','current','dirty') ORDER BY relname" \
        > "$output/$version-storage.txt"
}

case $mode in
    baseline)
        [[ $(db -Atc "$contract") == "$baseline_contract" ]]
        measure 016
        db -Atc "COPY dw_product_monthly.monthly TO STDOUT" > "$output/016-monthly.tsv"
        [[ -s $output/016-monthly.tsv ]]
        ;;
    candidate)
        [[ -s $output/016-monthly.tsv ]]
        [[ $(db -Atc "$contract") == "$baseline_contract" ]]
        [[ $(db -Atc "SELECT EXISTS (SELECT FROM dw_product_monthly.current WHERE generation=1)
            AND EXISTS (SELECT FROM dw.etl_gold_current WHERE generation=1)
            AND EXISTS (SELECT FROM dw_product_monthly.dirty
                WHERE NOT full_rebuild AND cardinality(months)=0)") == t ]]
        db -c "TRUNCATE dw_product_monthly.monthly, dw_product_monthly.current"
        db < sql/migrations/017_monthly_sequential_refresh.sql
        measure 017
        ;;
    repeat)
        # Restore the empty physical starting point on the same G1 fixture.
        installed=$(db -Atc "$contract")
        [[ ${installed%|*} == "${baseline_contract%|*}" ]]
        [[ $(db -Atc "SELECT EXISTS (SELECT FROM dw_product_monthly.current WHERE generation=1)
            AND EXISTS (SELECT FROM dw.etl_gold_current WHERE generation=1)
            AND EXISTS (SELECT FROM dw_product_monthly.dirty
                WHERE NOT full_rebuild AND cardinality(months)=0)") == t ]]
        db < sql/rollback/017_monthly_sequential_refresh.sql
        [[ $(db -Atc "$contract") == "$baseline_contract" ]]
        db -c "TRUNCATE dw_product_monthly.monthly, dw_product_monthly.current"
        bash "$root/run_monthly_017_validation.sh" baseline "$output"
        bash "$root/run_monthly_017_validation.sh" candidate "$output"
        ;;
    plans)
        aggregation() {
            sed -n '/^        WITH selected AS (/,/GROUPING SETS/p' "$1"
        }
        {
            printf 'EXPLAIN (ANALYZE, BUFFERS, SETTINGS, TIMING OFF)\n'
            aggregation sql/migrations/016_product_monthly_aggregates.sql |
                sed 's/WHERE rebuild_all OR .*$/WHERE true/'
            printf 'SET plan_cache_mode=force_generic_plan;\nPREPARE monthly_lookup(date) AS\n'
            aggregation sql/migrations/017_monthly_sequential_refresh.sql |
                sed 's/target_month/\$1/g'
            for month in 2025-01-01 2026-12-01; do
                printf "EXPLAIN (ANALYZE, BUFFERS, SETTINGS, TIMING OFF) EXECUTE monthly_lookup('%s');\n" "$month"
            done
        } | db > "$output/plans-reproduction.txt" 2>&1
        ;;
    verify)
        candidate_contract=$(db -Atc "$contract")
        [[ ${candidate_contract%|*} == "${baseline_contract%|*}" ]]
        [[ $candidate_contract != "$baseline_contract" ]]
        printf '%s\n' "$candidate_contract" > "$output/017-contract.txt"
        {
            cat <<'SQL'
BEGIN;
CREATE TEMP TABLE baseline (LIKE dw_product_monthly.monthly);
COPY baseline FROM STDIN;
SQL
            cat "$output/016-monthly.tsv"
            printf '\\.\n'
            cat "$root/monthly_017_cases.sql" "$root/monthly_change_fixture.sql" \
                "$root/monthly_017_after_fixture.sql" "$root/monthly_change_fixture.sql"
            cat <<'SQL'
SAVEPOINT before_dimensions;
SET LOCAL ROLE ceiba_etl;
UPDATE dw.dim_producto SET cod_categoria='D2353-017', categoria='Synthetic corrected category'
WHERE producto_id=1;
RESET ROLE;
TRUNCATE refresh_results;
SET LOCAL ROLE ceiba_etl;
INSERT INTO refresh_results SELECT dw_product_monthly.refresh_generation(2, repeat('6',64));
RESET ROLE;
DO $$
BEGIN
    IF NOT (SELECT result @> jsonb_build_object('status','rebuilt','generation',2,
        'months_rebuilt',(SELECT count(*) FROM dw_product_monthly.monthly WHERE grain=7))
        FROM refresh_results)
       OR NOT EXISTS (SELECT FROM dw_product_monthly.monthly WHERE grain=5
           AND item_key=jsonb_build_array('D2353-017','Synthetic corrected category')::text) THEN
        RAISE EXCEPTION 'Dimension rebuild did not produce expected G2 category';
    END IF;
    RAISE NOTICE 'Dimension rebuild: %', (SELECT result FROM refresh_results);
END
$$;
ROLLBACK TO before_dimensions;
TRUNCATE refresh_results;
SELECT cardinality(months) AS affected FROM dw_product_monthly.dirty
WHERE singleton AND NOT full_rebuild \gset
SET LOCAL ROLE ceiba_etl;
INSERT INTO refresh_results SELECT dw_product_monthly.refresh_generation(2, repeat('6',64));
RESET ROLE;
SELECT result @> jsonb_build_object('status','incremental','generation',2,
    'months_rebuilt', :affected, 'rows',(SELECT count(*) FROM dw_product_monthly.monthly))
    AND :affected = 3
    AND dw_product_monthly.can_serve(NULL,NULL,NULL,NULL)
    AND EXISTS (SELECT FROM dw.fact_ventas WHERE venta_id=-1603 AND total_linea=4.99)
    AND (SELECT total_linea FROM dw.fact_ventas
        WHERE venta_id = (SELECT min(venta_id) FROM dw.fact_ventas WHERE venta_id>0))
        = (SELECT (corrected->>'total_linea')::numeric + 0.01 FROM g1_state)
    AND NOT EXISTS (
        SELECT FROM g1_rows g LEFT JOIN dw_product_monthly.monthly m USING (month, grain, item_key)
        WHERE g.month NOT IN (DATE '2025-01-01', DATE '2026-09-01', DATE '2026-10-01')
          AND m.xmin::text IS DISTINCT FROM g.row_xmin
    )
    AND EXISTS (SELECT FROM dw.fact_factura WHERE factura_id=-1603 AND estado='A')
    AND NOT EXISTS (SELECT FROM dw.estados_venta_aprobados WHERE estado='A')
    AND EXISTS (SELECT FROM dw_product_monthly.dirty
        WHERE singleton AND NOT full_rebuild AND cardinality(months)=0) AS published
FROM refresh_results \gset
\if :published
SELECT result AS incremental_g2 FROM refresh_results;
\else
DO $$ BEGIN RAISE EXCEPTION 'Invalid G2 publication'; END $$;
\endif
\set monthly_017_caller_transaction
SQL
            cat "$root/monthly_017_reconciliation.sql"
            printf 'ROLLBACK;\n'
        } | db > "$output/017-directed.txt" 2>&1
        db < "$root/monthly_017_reconciliation.sql" > "$output/017-reconciliation-g1.txt" 2>&1
        db > "$output/017-locks.txt" 2>&1 <<'SQL'
BEGIN;
SELECT source_fingerprint AS fingerprint FROM dw.etl_gold_current WHERE singleton \gset
SET LOCAL ROLE ceiba_etl;
SELECT dw_product_monthly.refresh_generation(1, :'fingerprint');
RESET ROLE;
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_locks WHERE pid=pg_backend_pid()
        AND locktype='advisory' AND classid=0 AND objid=2026120101
        AND objsubid=1 AND mode='ExclusiveLock' AND granted)
       OR (SELECT count(*) FROM pg_locks WHERE pid=pg_backend_pid()
           AND locktype='relation' AND mode='ShareLock' AND granted AND relation IN (
               'dw.dim_fecha'::regclass, 'dw.dim_tienda'::regclass, 'dw.dim_producto'::regclass,
               'dw.estados_venta_aprobados'::regclass, 'dw.fact_factura'::regclass,
               'dw.fact_ventas'::regclass)) <> 6 THEN
        RAISE EXCEPTION 'Required publication locks missing';
    END IF;
    RAISE NOTICE 'Gold advisory lock 2026120101 and six SHARE locks verified';
END
$$;
ROLLBACK;
BEGIN ISOLATION LEVEL REPEATABLE READ;
DO $$
BEGIN
    BEGIN
        PERFORM dw_product_monthly.refresh_generation(1,
            (SELECT source_fingerprint FROM dw.etl_gold_current));
        RAISE EXCEPTION 'REPEATABLE READ accepted';
    EXCEPTION WHEN raise_exception THEN
        IF SQLERRM <> 'Monthly aggregation requires READ COMMITTED' THEN RAISE; END IF;
    END;
    RAISE NOTICE 'REPEATABLE READ rejected';
END
$$;
ROLLBACK;
SQL
        state="SELECT (SELECT md5(string_agg(t::text, E'\\n' ORDER BY month,grain,item_key))
                FROM dw_product_monthly.monthly t),
            (SELECT md5(t::text) FROM dw_product_monthly.current t),
            (SELECT md5(t::text) FROM dw_product_monthly.dirty t),
            (SELECT count(*) FROM pg_trigger
                WHERE tgfoid='dw_product_monthly.record_change()'::regprocedure AND tgenabled='O')"
        before=$(db -Atc "$state")
        db < sql/rollback/017_monthly_sequential_refresh.sql > "$output/017-rollback.txt"
        restored=$(db -Atc "$contract")
        after=$(db -Atc "$state")
        printf '%s\n%s\n%s\n' "$restored" "$before" "$after" >> "$output/017-rollback.txt"
        [[ $restored == "$baseline_contract" && $before == "$after" ]]
        db < sql/migrations/017_monthly_sequential_refresh.sql
        [[ $(db -Atc "$contract") == "$candidate_contract" ]]

        ;;
    *)
        exit 2
        ;;
esac
