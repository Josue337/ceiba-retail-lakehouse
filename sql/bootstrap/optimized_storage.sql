-- Fresh optimized warehouse only. Run immediately after migration 001.
BEGIN;

DO $$
DECLARE
    col record;
    populated boolean;
BEGIN
    IF to_regclass('dw.vw_facturas_analiticas') IS NOT NULL THEN
        RAISE EXCEPTION 'Optimized bootstrap requires a fresh dimensional schema';
    END IF;

    FOR col IN
        SELECT table_name
        FROM information_schema.tables
        WHERE table_schema = 'dw' AND table_type = 'BASE TABLE'
    LOOP
        EXECUTE format('SELECT EXISTS (SELECT FROM dw.%I)', col.table_name)
            INTO populated;
        IF populated THEN
            RAISE EXCEPTION 'Optimized bootstrap requires empty tables';
        END IF;
    END LOOP;

    FOR col IN
        SELECT table_name, column_name
        FROM information_schema.columns
        WHERE table_schema = 'dw'
          AND data_type = 'bigint'
          AND right(column_name, 3) = '_id'
    LOOP
        EXECUTE format(
            'ALTER TABLE dw.%I ALTER COLUMN %I TYPE integer',
            col.table_name, col.column_name
        );
    END LOOP;
END
$$;

ALTER TABLE dw.dim_cliente
    ALTER COLUMN cliente_hash TYPE bytea USING decode(cliente_hash, 'hex'),
    ADD CONSTRAINT cliente_hash_binary_length CHECK (octet_length(cliente_hash) = 32);

COMMIT;
