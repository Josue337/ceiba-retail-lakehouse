\set ON_ERROR_STOP on

BEGIN;

DO $$
BEGIN
    IF current_database() <> 'ceiba_dw_benchmark' THEN
        RAISE EXCEPTION 'Benchmark database required';
    END IF;
END
$$;

CREATE SCHEMA bench_original;
CREATE SCHEMA bench_optimized;

DO $$
DECLARE
    target_schema text;
    target_table text;
BEGIN
    FOREACH target_schema IN ARRAY
        ARRAY['bench_original', 'bench_optimized']
    LOOP
        FOREACH target_table IN ARRAY
            ARRAY[
                'dim_cliente',
                'fact_factura',
                'fact_ventas',
                'fact_pagos'
            ]
        LOOP
            EXECUTE format(
                'CREATE TABLE %I.%I
                 (LIKE dw.%I INCLUDING ALL)',
                target_schema,
                target_table,
                target_table
            );
        END LOOP;
    END LOOP;
END
$$;

DO $$
DECLARE
    constraint_name text;
BEGIN
    FOR constraint_name IN
        SELECT conname
        FROM pg_constraint
        WHERE conrelid =
            'bench_optimized.dim_cliente'::regclass
        AND contype = 'c'
        AND pg_get_constraintdef(oid)
            LIKE '%cliente_hash%'
    LOOP
        EXECUTE format(
            'ALTER TABLE bench_optimized.dim_cliente
             DROP CONSTRAINT %I',
            constraint_name
        );
    END LOOP;
END
$$;

ALTER TABLE bench_optimized.dim_cliente
    ALTER COLUMN cliente_id TYPE integer,
    ALTER COLUMN cliente_hash TYPE bytea
        USING decode(cliente_hash, 'hex');

ALTER TABLE bench_optimized.dim_cliente
    ADD CONSTRAINT cliente_hash_binary_length
    CHECK (octet_length(cliente_hash) = 32);

ALTER TABLE bench_optimized.fact_factura
    ALTER COLUMN factura_id TYPE integer,
    ALTER COLUMN tienda_id TYPE integer,
    ALTER COLUMN canal_id TYPE integer,
    ALTER COLUMN cliente_id TYPE integer;

ALTER TABLE bench_optimized.fact_ventas
    ALTER COLUMN venta_id TYPE integer,
    ALTER COLUMN factura_id TYPE integer,
    ALTER COLUMN producto_id TYPE integer;

ALTER TABLE bench_optimized.fact_pagos
    ALTER COLUMN pago_id TYPE integer,
    ALTER COLUMN factura_id TYPE integer,
    ALTER COLUMN medio_pago_id TYPE integer;

COMMIT;

SELECT
    table_schema,
    table_name,
    column_name,
    data_type
FROM information_schema.columns
WHERE table_schema IN (
    'bench_original',
    'bench_optimized'
)
AND (
    column_name LIKE '%_id'
    OR column_name = 'cliente_hash'
)
ORDER BY table_name, column_name, table_schema;
