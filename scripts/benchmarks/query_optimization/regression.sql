BEGIN;

DO $$
BEGIN
    IF current_database() <> 'ceiba_dw_benchmark' THEN
        RAISE EXCEPTION 'Benchmark database required';
    END IF;
END
$$;

-- Negative synthetic IDs isolate the cases from the full-volume fixture
-- and leave identity sequences untouched. Everything rolls back below.
INSERT INTO dw.dim_tienda (
    tienda_id, cod_tienda, nombre, formato, cod_zona,
    cod_municipio_dane, municipio, estado, fecha_apertura
) OVERRIDING SYSTEM VALUE
VALUES
    (-9101, 'D2343-A', 'Synthetic A', 'TEST', 'TEST', '99999', 'D2343 City', 'A', '2025-01-01'),
    (-9102, 'D2343-B', 'Synthetic B', 'TEST', 'TEST', '99999', NULL, 'A', '2025-01-01');

INSERT INTO dw.dim_producto (
    producto_id, sku, descripcion, cod_categoria, categoria,
    cod_marca, marca, es_marca_propia, unidad_medida, es_granel, tarifa_iva, activo
) OVERRIDING SYSTEM VALUE
VALUES
    (-9101, 'D2343-01', 'Synthetic one', 'TEST', NULL, NULL, NULL, NULL, 'UND', false, 0, true),
    (-9102, 'D2343-02', 'Synthetic two', 'TEST', NULL, NULL, NULL, true, 'KG', true, 0, true);

INSERT INTO dw.fact_factura (
    factura_id, tienda_id, fecha_id, hora_id, canal_id, prefijo, numero,
    subtotal, descuento, iva, total, estado, updated_at, lote
) OVERRIDING SYSTEM VALUE
SELECT id, store, 20250101, 0, 1, prefix, 1, amount, 0, 0,
    amount, state, '2025-01-01', 'historical'
FROM (VALUES
    (-9101, -9101, 'F1', 10.00, 'E'),
    (-9102, -9101, 'F2',  2.00, 'E'),
    (-9103, -9101, 'F3', 50.00, 'A'),
    (-9104, -9102, 'F1',  1.00, 'E')
) AS cases(id, store, prefix, amount, state);

INSERT INTO dw.fact_ventas (
    venta_id, factura_id, producto_id, linea, cantidad,
    precio_unitario, iva_linea, total_linea
) OVERRIDING SYSTEM VALUE
VALUES
    (-9101, -9101, -9101, 1, 1.000, 3.33, 0, 3.33),
    (-9102, -9101, -9101, 2, 1.000, 3.33, 0, 3.33),
    (-9103, -9101, -9102, 3, 0.125, 26.72, 0, 3.34),
    (-9104, -9102, -9102, 1, 2.000, 1.00, 0, 2.00),
    (-9105, -9103, -9101, 1, 1.000, 50.00, 0, 50.00),
    (-9106, -9104, -9101, 1, 1.000, 1.00, 0, 1.00);

INSERT INTO dw.fact_pagos (
    pago_id, factura_id, medio_pago_id, secuencia, valor
) OVERRIDING SYSTEM VALUE
VALUES
    (-9101, -9101, 1, 1, 3.33),
    (-9102, -9101, 1, 2, 3.34),
    (-9103, -9101, 2, 3, 3.32),
    (-9104, -9103, 2, 1, 50.00),
    (-9105, -9104, 1, 1, 1.00);

DO $$
BEGIN
    IF EXISTS (
        SELECT FROM pg_proc p
        JOIN pg_namespace reference_schema ON reference_schema.nspname = 'benchmark_reference'
        JOIN pg_proc reference ON reference.pronamespace = reference_schema.oid
            AND reference.proname = p.proname
            AND reference.proargtypes = p.proargtypes
        WHERE p.oid IN (
            'dw.product_analytics(date,date,text,text)'::regprocedure,
            'dw.payment_analytics(date,date,text,text)'::regprocedure
        ) AND (p.proowner, p.provolatile, p.prosecdef, p.proconfig)
            IS DISTINCT FROM
            (reference.proowner, reference.provolatile, reference.prosecdef, reference.proconfig)
    ) THEN
        RAISE EXCEPTION 'Analytics function security metadata differs from reference';
    END IF;

    IF EXISTS (
        SELECT FROM pg_proc p
        CROSS JOIN LATERAL aclexplode(COALESCE(p.proacl, acldefault('f', p.proowner))) a
        WHERE p.oid IN (
            'dw.product_analytics(date,date,text,text)'::regprocedure,
            'dw.payment_analytics(date,date,text,text)'::regprocedure
        ) AND a.grantee = 0 AND a.privilege_type = 'EXECUTE'
    ) THEN
        RAISE EXCEPTION 'PUBLIC can execute an analytics function';
    END IF;
END
$$;

SET LOCAL ROLE ceiba_api;
DO $$
DECLARE
    c record;
    products jsonb;
    payments jsonb;
BEGIN
    FOR c IN
        SELECT * FROM (VALUES
            ('all', NULL::date, NULL::date, NULL::text, NULL::text),
            ('start', '2026-08-25', NULL, NULL, NULL),
            ('end', NULL, '2025-01-02', NULL, NULL),
            ('date', '2025-01-01', '2025-01-01', NULL, NULL),
            ('city', NULL, NULL, 'D2343 City', NULL),
            ('store/null city', NULL, NULL, NULL, 'D2343-B'),
            ('combined', '2025-01-01', '2025-01-01', 'D2343 City', 'D2343-A'),
            ('empty', NULL, NULL, 'D2343 City', 'D2343-B')
        ) AS cases(label, start_date, end_date, city, store)
    LOOP
        products := dw.product_analytics(c.start_date, c.end_date, c.city, c.store);
        payments := dw.payment_analytics(c.start_date, c.end_date, c.city, c.store);
        IF products IS DISTINCT FROM benchmark_reference.product_analytics(
            c.start_date, c.end_date, c.city, c.store
        ) THEN
            RAISE EXCEPTION 'Products JSON differs for %', c.label;
        END IF;
        IF payments IS DISTINCT FROM benchmark_reference.payment_analytics(
            c.start_date, c.end_date, c.city, c.store
        ) THEN
            RAISE EXCEPTION 'Payments JSON differs for %', c.label;
        END IF;
        RAISE NOTICE 'Equivalent JSON for %', c.label;
    END LOOP;

    products := dw.product_analytics(NULL, NULL, NULL, 'D2343-A');
    payments := dw.payment_analytics(NULL, NULL, NULL, 'D2343-A');
    IF NOT products @> '{"summary":{"sales":12.00,"invoiceCount":2,"productCount":2},
        "categories":[{"invoiceCount":2,"productCount":2}],
        "brands":[{"invoiceCount":2,"productCount":2}],
        "products":[{"sku":"D2343-01","invoiceCount":1,"quantity":2.000}]}'::jsonb
    THEN
        RAISE EXCEPTION 'Product deduplication regression';
    END IF;
    IF NOT payments @> '{"summary":{"totalAmount":9.99,"paymentCount":3,
        "methodCount":2,"invoiceCount":1,"mixedInvoiceCount":1,"averagePayment":3.33},
        "methods":[{"amount":6.67,"paymentCount":2,"invoiceCount":1,"averagePayment":3.34}],
        "monthly":[{"month":"2025-01","amount":6.67,"paymentCount":2}],
        "reconciliation":{"invoiceCount":2,"invoiceAmount":12.00,
        "paymentAmount":9.99,"difference":-2.01,"missingPaymentCount":1,
        "mismatchedInvoiceCount":2}}'::jsonb
    THEN
        RAISE EXCEPTION 'Payment reconciliation regression';
    END IF;

    BEGIN
        PERFORM 1 FROM dw.dim_cliente LIMIT 1;
        RAISE EXCEPTION 'ceiba_api can read customer dimension';
    EXCEPTION WHEN insufficient_privilege THEN
        NULL;
    END;
    BEGIN
        UPDATE dw.fact_pagos SET valor = 0 WHERE false;
        RAISE EXCEPTION 'ceiba_api can update payments';
    EXCEPTION WHEN insufficient_privilege THEN
        NULL;
    END;

    BEGIN
        PERFORM dw.product_analytics('2025-01-02', '2025-01-01', NULL, NULL);
        RAISE EXCEPTION 'Invalid product range accepted';
    EXCEPTION WHEN raise_exception THEN
        IF SQLERRM <> 'Invalid date range' THEN RAISE; END IF;
    END;
    BEGIN
        PERFORM dw.payment_analytics('2025-01-02', '2025-01-01', NULL, NULL);
        RAISE EXCEPTION 'Invalid payment range accepted';
    EXCEPTION WHEN raise_exception THEN
        IF SQLERRM <> 'Invalid date range' THEN RAISE; END IF;
    END;
END
$$;

ROLLBACK;
