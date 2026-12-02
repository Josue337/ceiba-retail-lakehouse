\set ON_ERROR_STOP on
\timing on

BEGIN TRANSACTION
ISOLATION LEVEL REPEATABLE READ
READ ONLY;

DO $$
DECLARE
    target_schema text;
    metrics jsonb;
    baseline jsonb;
BEGIN
    IF current_database() <> 'ceiba_dw_benchmark' THEN
        RAISE EXCEPTION 'Benchmark database required';
    END IF;

    FOREACH target_schema IN ARRAY ARRAY[
        'bench_full_original',
        'bench_full_optimized'
    ]
    LOOP
        EXECUTE format(
            $query$
            SELECT jsonb_build_object(
                'invoice_count', count(*),
                'valid_invoice_count',
                    count(*) FILTER (WHERE estado = 'E'),
                'cancelled_invoice_count',
                    count(*) FILTER (WHERE estado = 'A'),
                'subtotal', sum(subtotal),
                'discount', sum(descuento),
                'tax', sum(iva),
                'invoice_total', sum(total),
                'valid_sales',
                    sum(total) FILTER (WHERE estado = 'E'),
                'detail_total', (
                    SELECT sum(total_linea)
                    FROM %1$I.fact_ventas
                ),
                'payment_total', (
                    SELECT sum(valor)
                    FROM %1$I.fact_pagos
                ),
                'quantity_sold', (
                    SELECT sum(cantidad)
                    FROM %1$I.fact_ventas
                ),
                'sales_targets', (
                    SELECT sum(meta_venta)
                    FROM %1$I.fact_metas
                )
            )
            FROM %1$I.fact_factura
            $query$,
            target_schema
        ) INTO metrics;

        IF (metrics->>'invoice_total')::numeric
           IS DISTINCT FROM
           (metrics->>'detail_total')::numeric
        OR (metrics->>'invoice_total')::numeric
           IS DISTINCT FROM
           (metrics->>'payment_total')::numeric
        THEN
            RAISE EXCEPTION
                'Financial reconciliation failed: %',
                target_schema;
        END IF;

        IF baseline IS NULL THEN
            baseline := metrics;
        ELSIF metrics IS DISTINCT FROM baseline THEN
            RAISE EXCEPTION 'Financial metrics mismatch';
        END IF;

        RAISE NOTICE '%: %',
            target_schema,
            jsonb_pretty(metrics);
    END LOOP;

    RAISE NOTICE
        'Financial reconciliation and equivalence: PASSED';
END
$$;

COMMIT;
