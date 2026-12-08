\set ON_ERROR_STOP on
BEGIN READ ONLY;
SELECT format(
    $query$
    WITH partitions AS (SELECT %1$I, count(*) AS n FROM %2$s GROUP BY %1$I)
    SELECT %3$L AS relation, count(*) AS periods, sum(n) AS rows,
        round(avg(n)) AS avg_rows_per_period, max(n) AS max_rows_per_period,
        percentile_disc(0.95) WITHIN GROUP (ORDER BY n) AS p95_rows_per_period,
        round(pg_total_relation_size(%3$L)::numeric / sum(n), 2) AS bytes_per_row
    FROM partitions
    $query$,
    a.attname, c.oid::regclass, c.oid::regclass::text
)
FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid
WHERE (c.oid, a.attname) IN (
    (to_regclass('benchmark_product_month.daily'), 'month'),
    (to_regclass('benchmark_product_date.daily'), 'fecha_id'),
    (to_regclass('benchmark_product_date_int.daily'), 'fecha_id')
)
ORDER BY c.oid::regclass::text
\gexec
COMMIT;
