\set ON_ERROR_STOP on
BEGIN READ ONLY;
WITH relations AS (
    SELECT c.oid, c.relname, c.reltoastrelid
    FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname LIKE 'benchmark_product_%'
      AND c.relkind IN ('r', 'm')
)
SELECT oid::regclass AS relation,
    pg_relation_size(oid) AS heap_bytes,
    pg_relation_size(oid, 'fsm') AS fsm_bytes,
    pg_relation_size(oid, 'vm') AS vm_bytes,
    CASE WHEN reltoastrelid <> 0 THEN pg_total_relation_size(reltoastrelid)
        ELSE 0 END AS toast_total_bytes,
    pg_table_size(oid) AS table_bytes, pg_indexes_size(oid) AS indexes_bytes,
    pg_total_relation_size(oid) AS total_bytes,
    round(pg_total_relation_size(oid) / 1048576.0, 3) AS total_mib
FROM relations ORDER BY 1;

SELECT i.indrelid::regclass AS relation, i.indexrelid::regclass AS index,
    pg_relation_size(i.indexrelid) AS main_bytes,
    pg_total_relation_size(i.indexrelid) AS total_bytes,
    round(pg_total_relation_size(i.indexrelid) / 1048576.0, 3) AS total_mib,
    c.reltuples::bigint AS estimated_logical_entries,
    pg_get_indexdef(i.indexrelid) AS definition, s.idx_scan
FROM pg_index i JOIN pg_stat_all_indexes s ON s.indexrelid = i.indexrelid
JOIN pg_class c ON c.oid = i.indexrelid
WHERE s.schemaname LIKE 'benchmark_product_%'
ORDER BY 1, 2;

SELECT grain, count(*) AS rows, round(avg(pg_column_size(d)), 2) AS avg_tuple_bytes
FROM benchmark_product_rollup.daily AS d GROUP BY grain ORDER BY grain;

SELECT count(*) AS rows,
    round(pg_relation_size('benchmark_product_rollup.daily')::numeric / count(*), 2)
        AS avg_heap_bytes_per_row,
    round(pg_total_relation_size('benchmark_product_rollup.daily')::numeric / count(*), 2)
        AS avg_total_bytes_per_row
FROM benchmark_product_rollup.daily;

-- TOAST totals are already included in pg_table_size above.
SELECT format(
    'SELECT %L AS owner_relation, count(*) AS toast_chunks, '
    'pg_relation_size(%s::oid::regclass) AS toast_heap_bytes, '
    'pg_indexes_size(%s::oid::regclass) AS toast_index_bytes, '
    'pg_total_relation_size(%s::oid::regclass) AS toast_total_bytes FROM %s',
    c.oid::regclass::text, c.reltoastrelid, c.reltoastrelid,
    c.reltoastrelid, c.reltoastrelid::regclass
)
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname LIKE 'benchmark_product_%' AND c.reltoastrelid <> 0
ORDER BY c.oid::regclass::text
\gexec
COMMIT;
