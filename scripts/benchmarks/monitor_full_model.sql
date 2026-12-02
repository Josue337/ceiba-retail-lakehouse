\set ON_ERROR_STOP on
\pset pager off

SELECT
    clock_timestamp() AS measured_at,
    COALESCE(
        SUM(pg_total_relation_size(c.oid))
        FILTER (
            WHERE n.nspname = 'bench_full_original'
        ), 0
    ) AS original_bytes,
    COALESCE(
        SUM(pg_total_relation_size(c.oid))
        FILTER (
            WHERE n.nspname = 'bench_full_optimized'
        ), 0
    ) AS optimized_bytes,
    pg_database_size(current_database()) AS database_bytes,
    pg_current_wal_lsn() AS wal_lsn,
    COALESCE(
        (SELECT SUM(size) FROM pg_ls_waldir()), 0
    ) AS cluster_wal_bytes,
    COALESCE(
        (SELECT SUM(size) FROM pg_ls_tmpdir()), 0
    ) AS temporary_bytes
FROM pg_class c
JOIN pg_namespace n
    ON n.oid = c.relnamespace
WHERE c.relkind = 'r'
  AND n.nspname IN (
      'bench_full_original',
      'bench_full_optimized'
  );

\watch 1
