\set ON_ERROR_STOP on
\timing on

BEGIN;

DO $$
BEGIN
    IF current_database() <> 'ceiba_dw_benchmark' THEN
        RAISE EXCEPTION 'Benchmark database required';
    END IF;
END
$$;

CREATE SCHEMA bench_full_original;
CREATE SCHEMA bench_full_optimized;

DO $$
DECLARE
    target_schema text;
    table_name text;
    fk record;
    tables text[] := ARRAY[
        'dim_canal',
        'dim_cliente',
        'dim_fecha',
        'dim_hora',
        'dim_horario_tienda',
        'dim_medio_pago',
        'dim_producto',
        'dim_tienda',
        'fact_factura',
        'fact_metas',
        'fact_pagos',
        'fact_ventas'
    ];
BEGIN
    FOREACH target_schema IN ARRAY ARRAY[
        'bench_full_original',
        'bench_full_optimized'
    ]
    LOOP
        FOREACH table_name IN ARRAY tables
        LOOP
            EXECUTE format(
                'CREATE TABLE %I.%I
                 (LIKE dw.%I INCLUDING ALL)',
                target_schema,
                table_name,
                table_name
            );
        END LOOP;
    END LOOP;

    FOR fk IN
        SELECT
            c.conname,
            t.relname AS source_table,
            pg_get_constraintdef(c.oid) AS definition
        FROM pg_constraint c
        JOIN pg_class t ON t.oid = c.conrelid
        JOIN pg_namespace n ON n.oid = t.relnamespace
        WHERE n.nspname = 'dw'
          AND c.contype = 'f'
          AND t.relname = ANY(tables)
    LOOP
        EXECUTE format(
            'ALTER TABLE bench_full_original.%I
             ADD CONSTRAINT %I %s',
            fk.source_table,
            fk.conname,
            replace(
                fk.definition,
                'REFERENCES dw.',
                'REFERENCES bench_full_original.'
            )
        );
    END LOOP;
END
$$;

DO $$
DECLARE
    col record;
BEGIN
    FOR col IN
        SELECT table_name, column_name
        FROM information_schema.columns
        WHERE table_schema = 'bench_full_optimized'
          AND data_type = 'bigint'
          AND column_name LIKE '%\_id' ESCAPE '\'
    LOOP
        EXECUTE format(
            'ALTER TABLE bench_full_optimized.%I
             ALTER COLUMN %I TYPE integer',
            col.table_name,
            col.column_name
        );
    END LOOP;
END
$$;

ALTER TABLE bench_full_optimized.dim_cliente
    ALTER COLUMN cliente_hash TYPE bytea
    USING decode(cliente_hash, 'hex');

ALTER TABLE bench_full_optimized.dim_cliente
    ADD CONSTRAINT cliente_hash_binary_length
    CHECK (octet_length(cliente_hash) = 32);

DO $$
DECLARE
    fk record;
BEGIN
    FOR fk IN
        SELECT
            c.conname,
            t.relname AS source_table,
            pg_get_constraintdef(c.oid) AS definition
        FROM pg_constraint c
        JOIN pg_class t ON t.oid = c.conrelid
        JOIN pg_namespace n ON n.oid = t.relnamespace
        WHERE n.nspname = 'dw'
          AND c.contype = 'f'
    LOOP
        EXECUTE format(
            'ALTER TABLE bench_full_optimized.%I
             ADD CONSTRAINT %I %s',
            fk.source_table,
            fk.conname,
            replace(
                fk.definition,
                'REFERENCES dw.',
                'REFERENCES bench_full_optimized.'
            )
        );
    END LOOP;
END
$$;

DO $$
DECLARE
    target_schema text;
    table_count integer;
    fk_count integer;
BEGIN
    FOREACH target_schema IN ARRAY ARRAY[
        'bench_full_original',
        'bench_full_optimized'
    ]
    LOOP
        SELECT count(*) INTO table_count
        FROM information_schema.tables
        WHERE table_schema = target_schema
          AND table_type = 'BASE TABLE';

        SELECT count(*) INTO fk_count
        FROM pg_constraint c
        JOIN pg_namespace n
            ON n.oid = c.connamespace
        WHERE n.nspname = target_schema
          AND c.contype = 'f';

        IF table_count <> 12 OR fk_count <> 11 THEN
            RAISE EXCEPTION
                'Invalid model: %, tables=%, foreign keys=%',
                target_schema, table_count, fk_count;
        END IF;

        RAISE NOTICE
            '%: % tables, % foreign keys',
            target_schema, table_count, fk_count;
    END LOOP;

    IF EXISTS (
        SELECT 1
        FROM pg_constraint c
        JOIN pg_class src ON src.oid = c.conrelid
        JOIN pg_class dst ON dst.oid = c.confrelid
        JOIN pg_namespace sn ON sn.oid = src.relnamespace
        WHERE sn.nspname IN (
            'bench_full_original',
            'bench_full_optimized'
        )
          AND c.contype = 'f'
          AND src.relnamespace <> dst.relnamespace
    ) THEN
        RAISE EXCEPTION 'Cross-schema foreign key detected';
    END IF;
END
$$;

COMMIT;
