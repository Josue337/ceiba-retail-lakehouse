\set ON_ERROR_STOP on
\pset pager off

BEGIN TRANSACTION READ ONLY;

DO $$
BEGIN
    IF current_database() <> 'ceiba_dw_benchmark' THEN
        RAISE EXCEPTION 'Benchmark database required';
    END IF;
END
$$;

WITH sizes AS (
    SELECT
        relname AS table_name,
        SUM(pg_total_relation_size(relid))
            FILTER (
                WHERE schemaname = 'bench_full_original'
            ) AS original_bytes,
        SUM(pg_total_relation_size(relid))
            FILTER (
                WHERE schemaname = 'bench_full_optimized'
            ) AS optimized_bytes
    FROM pg_stat_user_tables
    WHERE schemaname IN (
        'bench_full_original',
        'bench_full_optimized'
    )
    GROUP BY relname
),
summary AS (
    SELECT * FROM sizes

    UNION ALL

    SELECT
        'TOTAL',
        SUM(original_bytes),
        SUM(optimized_bytes)
    FROM sizes
)
SELECT
    table_name,
    original_bytes,
    optimized_bytes,
    round(original_bytes / 1048576.0, 2)
        AS original_mib,
    round(optimized_bytes / 1048576.0, 2)
        AS optimized_mib,
    round(
        (original_bytes - optimized_bytes) / 1048576.0,
        2
    ) AS saved_mib,
    round(
        100.0 * (original_bytes - optimized_bytes)
        / NULLIF(original_bytes, 0),
        2
    ) AS reduction_pct
FROM summary
ORDER BY
    CASE WHEN table_name = 'TOTAL' THEN 1 ELSE 0 END,
    original_bytes DESC;

COMMIT;
