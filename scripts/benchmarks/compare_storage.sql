\set ON_ERROR_STOP on

SELECT
    clock_timestamp() AS measured_at,
    current_database() AS database_name,
    pg_database_size(current_database()) AS database_bytes,
    pg_current_wal_lsn() AS wal_lsn;

SELECT
    n.nspname AS schema_name,
    c.relname AS table_name,
    pg_relation_size(c.oid) AS heap_bytes,
    pg_indexes_size(c.oid) AS index_bytes,
    pg_total_relation_size(c.oid) AS total_bytes,
    ROUND(
        pg_total_relation_size(c.oid)::numeric
        / 1048576,
        2
    ) AS total_mib
FROM pg_class c
JOIN pg_namespace n
    ON n.oid = c.relnamespace
WHERE c.relkind = 'r'
AND n.nspname IN (
    'bench_original',
    'bench_optimized'
)
ORDER BY c.relname, n.nspname;

WITH sizes AS (
    SELECT
        n.nspname AS schema_name,
        SUM(pg_total_relation_size(c.oid)) AS bytes
    FROM pg_class c
    JOIN pg_namespace n
        ON n.oid = c.relnamespace
    WHERE c.relkind = 'r'
    AND n.nspname IN (
        'bench_original',
        'bench_optimized'
    )
    GROUP BY n.nspname
)
SELECT
    schema_name,
    bytes,
    ROUND(bytes / 1048576.0, 2) AS total_mib
FROM sizes
ORDER BY schema_name;
