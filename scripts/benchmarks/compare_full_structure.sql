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

\echo === COLUMN TYPE DIFFERENCES ===

WITH original AS (
    SELECT *
    FROM information_schema.columns
    WHERE table_schema = 'bench_full_original'
),
optimized AS (
    SELECT *
    FROM information_schema.columns
    WHERE table_schema = 'bench_full_optimized'
)
SELECT
    COALESCE(o.table_name, n.table_name) AS table_name,
    COALESCE(o.column_name, n.column_name) AS column_name,
    o.data_type AS original_type,
    n.data_type AS optimized_type,
    o.numeric_precision AS original_precision,
    n.numeric_precision AS optimized_precision,
    o.numeric_scale AS original_scale,
    n.numeric_scale AS optimized_scale,
    o.is_nullable AS original_nullable,
    n.is_nullable AS optimized_nullable
FROM original o
FULL JOIN optimized n
    ON o.table_name = n.table_name
    AND o.column_name = n.column_name
WHERE ROW(
    o.data_type,
    o.numeric_precision,
    o.numeric_scale,
    o.is_nullable,
    o.character_maximum_length,
    o.is_identity,
    o.identity_generation,
    o.ordinal_position
) IS DISTINCT FROM ROW(
    n.data_type,
    n.numeric_precision,
    n.numeric_scale,
    n.is_nullable,
    n.character_maximum_length,
    n.is_identity,
    n.identity_generation,
    n.ordinal_position
)
ORDER BY 1, 2;

\echo === TABLE CONSTRAINTS ===

SELECT
    ns.nspname AS schema_name,
    tbl.relname AS table_name,
    con.conname AS constraint_name,
    con.contype AS constraint_type,
    pg_get_constraintdef(con.oid) AS definition
FROM pg_constraint con
JOIN pg_class tbl
    ON tbl.oid = con.conrelid
JOIN pg_namespace ns
    ON ns.oid = tbl.relnamespace
WHERE ns.nspname IN (
    'bench_full_original',
    'bench_full_optimized'
)
ORDER BY 2, 1, 3;

\echo === INDEX DEFINITIONS ===

SELECT
    schemaname,
    tablename,
    indexname,
    indexdef
FROM pg_indexes
WHERE schemaname IN (
    'bench_full_original',
    'bench_full_optimized'
)
ORDER BY tablename, schemaname, indexname;

\echo === PRODUCTION MODEL INVENTORY ===

SELECT
    table_name,
    COUNT(*) AS columns
FROM information_schema.columns
WHERE table_schema = 'dw'
GROUP BY table_name
ORDER BY table_name;

COMMIT;
