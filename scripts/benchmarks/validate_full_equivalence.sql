\set ON_ERROR_STOP on
\timing on
\pset pager off

BEGIN TRANSACTION
ISOLATION LEVEL REPEATABLE READ
READ ONLY;

DO $$
DECLARE
    item record;
    original_count bigint;
    optimized_count bigint;
    differences bigint;
    original_columns text;
    optimized_columns text;
    total_rows bigint := 0;
BEGIN
    IF current_database() <> 'ceiba_dw_benchmark' THEN
        RAISE EXCEPTION 'Benchmark database required';
    END IF;

    FOR item IN
        SELECT *
        FROM (
            VALUES
                ('dim_canal', 4),
                ('dim_cliente', 125000),
                ('dim_fecha', 730),
                ('dim_hora', 1440),
                ('dim_horario_tienda', 1246),
                ('dim_medio_pago', 7),
                ('dim_producto', 3465),
                ('dim_tienda', 150),
                ('fact_factura', 730000),
                ('fact_metas', 3600),
                ('fact_pagos', 760000),
                ('fact_ventas', 2665000)
        ) AS t(table_name, expected_count)
    LOOP
        EXECUTE format(
            'SELECT count(*) FROM bench_full_original.%I',
            item.table_name
        ) INTO original_count;

        EXECUTE format(
            'SELECT count(*) FROM bench_full_optimized.%I',
            item.table_name
        ) INTO optimized_count;

        IF original_count <> item.expected_count
           OR optimized_count <> item.expected_count
        THEN
            RAISE EXCEPTION
                'Count mismatch: %, original=%, optimized=%, expected=%',
                item.table_name,
                original_count,
                optimized_count,
                item.expected_count;
        END IF;

        SELECT
            string_agg(
                format('%I', column_name),
                ', ' ORDER BY ordinal_position
            ),
            string_agg(
                CASE
                    WHEN column_name = 'cliente_hash'
                    THEN 'encode(cliente_hash, ''hex'')'
                    ELSE format('%I', column_name)
                END,
                ', ' ORDER BY ordinal_position
            )
        INTO original_columns, optimized_columns
        FROM information_schema.columns
        WHERE table_schema = 'bench_full_original'
          AND table_name = item.table_name;

        EXECUTE format(
            'SELECT count(*) FROM (
                (
                    SELECT %s FROM bench_full_original.%I
                    EXCEPT ALL
                    SELECT %s FROM bench_full_optimized.%I
                )
                UNION ALL
                (
                    SELECT %s FROM bench_full_optimized.%I
                    EXCEPT ALL
                    SELECT %s FROM bench_full_original.%I
                )
            ) AS differences',
            original_columns,
            item.table_name,
            optimized_columns,
            item.table_name,
            optimized_columns,
            item.table_name,
            original_columns,
            item.table_name
        ) INTO differences;

        IF differences <> 0 THEN
            RAISE EXCEPTION
                'Data mismatch: %, differences=%',
                item.table_name,
                differences;
        END IF;

        total_rows := total_rows + original_count;

        RAISE NOTICE
            '%: PASSED, rows=%, differences=%',
            item.table_name,
            original_count,
            differences;
    END LOOP;

    RAISE NOTICE
        'All 12 tables passed. Total rows per model: %',
        total_rows;
END
$$;

COMMIT;

\echo === FULL MODEL EXACT EQUIVALENCE PASSED ===
