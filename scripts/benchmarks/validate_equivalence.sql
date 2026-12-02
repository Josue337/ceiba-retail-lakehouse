\set ON_ERROR_STOP on
\timing on

BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;

DO $$
DECLARE
    table_name text;
    differences bigint;
BEGIN
    IF current_database() <> 'ceiba_dw_benchmark' THEN
        RAISE EXCEPTION 'Benchmark database required';
    END IF;

    SELECT COUNT(*)
    INTO differences
    FROM bench_original.dim_cliente o
    FULL JOIN bench_optimized.dim_cliente n
        USING (cliente_id)
    WHERE o.cliente_id IS NULL
       OR n.cliente_id IS NULL
       OR o.cliente_hash IS DISTINCT FROM
          encode(n.cliente_hash, 'hex')
       OR o.cod_municipio_dane IS DISTINCT FROM
          n.cod_municipio_dane
       OR o.genero IS DISTINCT FROM n.genero;

    IF differences <> 0 THEN
        RAISE EXCEPTION
            'Customer differences: %', differences;
    END IF;

    RAISE NOTICE 'dim_cliente: PASSED';

    FOREACH table_name IN ARRAY ARRAY[
        'fact_factura',
        'fact_ventas',
        'fact_pagos'
    ]
    LOOP
        EXECUTE format(
            'SELECT COUNT(*) FROM (
                (
                    SELECT * FROM bench_original.%1$I
                    EXCEPT ALL
                    SELECT * FROM bench_optimized.%1$I
                )
                UNION ALL
                (
                    SELECT * FROM bench_optimized.%1$I
                    EXCEPT ALL
                    SELECT * FROM bench_original.%1$I
                )
            ) AS differences',
            table_name
        )
        INTO differences;

        IF differences <> 0 THEN
            RAISE EXCEPTION
                'Table % differences: %',
                table_name, differences;
        END IF;

        RAISE NOTICE '%: PASSED', table_name;
    END LOOP;
END
$$;

COMMIT;

\echo === EXACT DATA EQUIVALENCE PASSED ===
