#!/usr/bin/env bash
set -euo pipefail
root=scripts/benchmarks/query_optimization
out=${1:?expected an output directory}
mkdir -p "$out"
db() { docker exec -i ceiba-dw-perf psql -X -v ON_ERROR_STOP=1 -U ceiba_admin -d ceiba_dw_benchmark "$@"; }
[[ $(docker inspect --format '{{.State.Running}} {{.HostConfig.NanoCpus}} {{.HostConfig.Memory}} {{.HostConfig.NetworkMode}}' ceiba-dw-perf) == 'true 2000000000 2147483648 none' ]]
[[ $(db -Atc "SELECT current_setting('server_version_num')") == 170012 ]]

for run in 1 2 3; do
    db -Atc "SELECT temp_bytes,temp_files FROM pg_stat_database WHERE datname=current_database()" \
        > "$out/016-lifecycle-temp-$run.txt"
    {
        echo "BEGIN;"
        cat "$root/monthly_lifecycle_rehearsal.sql"
        # The surrounding rollback owns the rehearsal transaction.
        sed '1d;$d' sql/migrations/016_product_monthly_aggregates.sql
        cat <<'SQL'
SELECT source_fingerprint AS fingerprint FROM dw.etl_gold_current WHERE singleton \gset
SET LOCAL ROLE ceiba_etl;
\echo initialization
\timing on
SELECT dw_product_monthly.refresh_generation(1, :'fingerprint');
\timing off
RESET ROLE;
SAVEPOINT initialized;
SQL
        cat "$root/monthly_change_fixture.sql"
        cat <<'SQL'
DO $$
BEGIN
    BEGIN
        PERFORM dw_product_monthly.refresh_generation(1, (
            SELECT source_fingerprint FROM dw.etl_publicaciones
            WHERE execution_id = '00000000-0000-4000-8000-000000000001'
        ));
        RAISE EXCEPTION 'Obsolete receipt accepted';
    EXCEPTION WHEN no_data_found THEN NULL;
    END;
END
$$;
SET LOCAL ROLE ceiba_etl;
\echo incremental
\timing on
SELECT dw_product_monthly.refresh_generation(2, repeat('6', 64));
\timing off
RESET ROLE;
SET LOCAL ROLE ceiba_api;
DO $$
BEGIN
    IF (dw.lakehouse_status()->'summary'->>'tableCount')::int IS DISTINCT FROM 12 THEN
        RAISE EXCEPTION 'Official Gold table inventory changed';
    END IF;
END
$$;
RESET ROLE;
ROLLBACK TO SAVEPOINT initialized;
SQL
        cat "$root/monthly_change_fixture.sql"
        cat <<'SQL'
INSERT INTO dw.estados_venta_aprobados VALUES ('A');
SET LOCAL ROLE ceiba_etl;
\echo rebuilding
\timing on
SELECT dw_product_monthly.refresh_generation(2, repeat('6', 64));
\timing off
RESET ROLE;
ROLLBACK;
SQL
    } | db > "$out/016-lifecycle-$run.txt" 2>&1
    db -Atc "SELECT temp_bytes,temp_files FROM pg_stat_database WHERE datname=current_database()" \
        >> "$out/016-lifecycle-temp-$run.txt"
done
