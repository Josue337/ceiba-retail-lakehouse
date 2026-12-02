\set ON_ERROR_STOP on

SELECT
    clock_timestamp() AS measured_at,
    current_database() AS database_name,
    pg_database_size(current_database()) AS database_bytes,
    pg_current_wal_lsn() AS wal_lsn;

SELECT
    n.nspname AS schema_name,
    SUM(pg_relation_size(c.oid)) AS heap_bytes,
    SUM(pg_indexes_size(c.oid)) AS index_bytes,
    SUM(pg_total_relation_size(c.oid)) AS total_bytes
FROM pg_class c
JOIN pg_namespace n
    ON n.oid = c.relnamespace
WHERE c.relkind = 'r'
  AND (
      n.nspname IN ('dw', 'dw_staging')
      OR n.nspname LIKE 'pg_temp_%'
  )
GROUP BY n.nspname
ORDER BY n.nspname;

SELECT
    schemaname,
    relname,
    n_live_tup,
    n_dead_tup,
    pg_total_relation_size(relid) AS total_bytes
FROM pg_stat_user_tables
WHERE schemaname IN ('dw', 'dw_staging')
ORDER BY total_bytes DESC;

SELECT
    temp_files,
    temp_bytes,
    stats_reset
FROM pg_stat_database
WHERE datname = current_database();

SELECT
    wal_records,
    wal_fpi,
    wal_bytes,
    stats_reset
FROM pg_stat_wal;
