BEGIN;

CREATE FUNCTION dw.payment_analytics(
    p_start_date DATE,
    p_end_date DATE,
    p_city TEXT,
    p_store TEXT
)
RETURNS JSONB
LANGUAGE plpgsql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    result JSONB;
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM dw.estados_venta_aprobados
    ) THEN
        RAISE EXCEPTION 'Approved sales states unavailable';
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM dw.etl_publicaciones
    ) THEN
        RAISE EXCEPTION 'Warehouse publication unavailable';
    END IF;

    IF p_start_date IS NOT NULL
       AND p_end_date IS NOT NULL
       AND p_start_date > p_end_date THEN
        RAISE EXCEPTION 'Invalid date range';
    END IF;

    WITH approved_invoices AS (
        SELECT
            f.factura_id,
            f.fecha,
            f.total
        FROM dw.vw_facturas_analiticas f
        JOIN dw.estados_venta_aprobados e
            ON e.estado = f.estado
        WHERE
            (p_start_date IS NULL OR f.fecha >= p_start_date)
            AND (p_end_date IS NULL OR f.fecha <= p_end_date)
            AND (p_city IS NULL OR f.municipio = p_city)
            AND (p_store IS NULL OR f.cod_tienda = p_store)
    ),
    filtered AS (
        SELECT
            p.factura_id,
            f.fecha,
            p.medio_pago_id,
            m.cod_medio_pago,
            m.nombre,
            m.tipo,
            p.valor
        FROM approved_invoices f
        JOIN dw.fact_pagos p
            ON p.factura_id = f.factura_id
        JOIN dw.dim_medio_pago m
            ON m.medio_pago_id = p.medio_pago_id
    ),
    totals AS (
        SELECT
            COALESCE(SUM(valor), 0) AS amount,
            COUNT(*) AS payment_count,
            COUNT(DISTINCT medio_pago_id) AS method_count,
            COUNT(DISTINCT factura_id) AS invoice_count,
            COALESCE(ROUND(AVG(valor), 2), 0) AS average_payment
        FROM filtered
    ),
    invoice_payments AS (
        SELECT
            factura_id,
            COUNT(*) AS payment_count,
            COUNT(DISTINCT medio_pago_id) AS method_count,
            SUM(valor) AS amount
        FROM filtered
        GROUP BY factura_id
    ),
    methods AS (
        SELECT
            cod_medio_pago AS code,
            nombre AS name,
            tipo AS type,
            SUM(valor) AS amount,
            COUNT(*) AS payment_count,
            COUNT(DISTINCT factura_id) AS invoice_count,
            ROUND(AVG(valor), 2) AS average_payment
        FROM filtered
        GROUP BY cod_medio_pago, nombre, tipo
    ),
    monthly AS (
        SELECT
            TO_CHAR(fecha, 'YYYY-MM') AS month,
            cod_medio_pago AS code,
            nombre AS name,
            SUM(valor) AS amount,
            COUNT(*) AS payment_count
        FROM filtered
        GROUP BY
            TO_CHAR(fecha, 'YYYY-MM'),
            cod_medio_pago,
            nombre
    ),
    reconciliation AS (
        SELECT
            COUNT(*) AS invoice_count,
            COALESCE(SUM(f.total), 0) AS invoice_amount,
            COALESCE(SUM(p.amount), 0) AS payment_amount,
            COUNT(*) FILTER (
                WHERE p.factura_id IS NULL
            ) AS missing_payment_count,
            COUNT(*) FILTER (
                WHERE f.total <> COALESCE(p.amount, 0)
            ) AS mismatched_invoice_count
        FROM approved_invoices f
        LEFT JOIN invoice_payments p
            ON p.factura_id = f.factura_id
    )
    SELECT jsonb_build_object(
        'summary',
        jsonb_build_object(
            'totalAmount', t.amount,
            'paymentCount', t.payment_count,
            'methodCount', t.method_count,
            'invoiceCount', t.invoice_count,
            'averagePayment', t.average_payment,
            'mixedInvoiceCount', (
                SELECT COUNT(*)
                FROM invoice_payments
                WHERE method_count >= 2
            ),
            'mainMethod', (
                SELECT jsonb_build_object(
                    'code', m.code,
                    'name', m.name,
                    'amount', m.amount
                )
                FROM methods m
                ORDER BY m.amount DESC, m.code
                LIMIT 1
            )
        ),
        'methods',
        COALESCE(
            (
                SELECT jsonb_agg(
                    jsonb_build_object(
                        'code', m.code,
                        'name', m.name,
                        'type', m.type,
                        'amount', m.amount,
                        'paymentCount', m.payment_count,
                        'invoiceCount', m.invoice_count,
                        'averagePayment', m.average_payment,
                        'share', ROUND(
                            m.amount * 100 /
                            NULLIF(t.amount, 0),
                            2
                        )
                    )
                    ORDER BY m.amount DESC, m.code
                )
                FROM methods m
            ),
            '[]'::JSONB
        ),
        'monthly',
        COALESCE(
            (
                SELECT jsonb_agg(
                    jsonb_build_object(
                        'month', m.month,
                        'code', m.code,
                        'name', m.name,
                        'amount', m.amount,
                        'paymentCount', m.payment_count
                    )
                    ORDER BY m.month, m.code
                )
                FROM monthly m
            ),
            '[]'::JSONB
        ),
        'reconciliation',
        jsonb_build_object(
            'invoiceCount', r.invoice_count,
            'invoiceAmount', r.invoice_amount,
            'paymentAmount', r.payment_amount,
            'difference', r.payment_amount - r.invoice_amount,
            'missingPaymentCount', r.missing_payment_count,
            'mismatchedInvoiceCount', r.mismatched_invoice_count
        )
    )
    INTO result
    FROM totals t
    CROSS JOIN reconciliation r;

    RETURN result;
END;
$function$;

REVOKE ALL ON FUNCTION dw.payment_analytics(
    DATE, DATE, TEXT, TEXT
) FROM PUBLIC;

GRANT EXECUTE ON FUNCTION dw.payment_analytics(
    DATE, DATE, TEXT, TEXT
) TO ceiba_api;

COMMIT;
