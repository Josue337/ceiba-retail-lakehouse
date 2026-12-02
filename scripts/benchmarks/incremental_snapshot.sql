\set ON_ERROR_STOP on
\pset tuples_only on
\pset format unaligned

BEGIN TRANSACTION
ISOLATION LEVEL REPEATABLE READ
READ ONLY;

DO $$
BEGIN
    IF current_database() <> 'ceiba_dw_benchmark' THEN
        RAISE EXCEPTION 'Benchmark database required';
    END IF;
END
$$;

SET LOCAL search_path TO bench_full_optimized, pg_catalog;

SELECT
    'customers',
    count(*),
    md5(
        string_agg(
            md5(to_jsonb(c)::text),
            '' ORDER BY cliente_id
        )
    )
FROM dim_cliente c
WHERE cliente_id > 125000;

SELECT
    'invoices',
    count(*),
    md5(
        string_agg(
            md5(to_jsonb(f)::text),
            '' ORDER BY factura_id
        )
    )
FROM fact_factura f
WHERE numero > 730000
   OR factura_id BETWEEN 1 AND 101;

SELECT
    'details',
    count(*),
    md5(
        string_agg(
            md5(to_jsonb(v)::text),
            '' ORDER BY venta_id
        )
    )
FROM fact_ventas v
WHERE factura_id > 730000;

SELECT
    'payments',
    count(*),
    md5(
        string_agg(
            md5(to_jsonb(p)::text),
            '' ORDER BY pago_id
        )
    )
FROM fact_pagos p
WHERE factura_id > 730000;

COMMIT;
