BEGIN;

-- CREATE OR REPLACE preserves existing owners and function ACLs.
CREATE OR REPLACE FUNCTION dw.product_analytics(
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
AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM dw.estados_venta_aprobados
    ) THEN
        RAISE EXCEPTION 'Sales status policy is not configured';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM dw.etl_publicaciones
    ) THEN
        RAISE EXCEPTION 'Warehouse publication is unavailable';
    END IF;

    IF p_start_date IS NOT NULL
       AND p_end_date IS NOT NULL
       AND p_start_date > p_end_date THEN
        RAISE EXCEPTION 'Invalid date range';
    END IF;

    RETURN (
        WITH product_map AS MATERIALIZED (
            SELECT
            p.producto_id,
            p.sku,
            p.descripcion,
            p.cod_categoria,
            p.categoria,
            p.cod_marca,
            p.marca,
            p.es_marca_propia,
            p.unidad_medida,
                DENSE_RANK() OVER (
                    ORDER BY cod_categoria, categoria
                )::integer AS category_id,
                DENSE_RANK() OVER (
                    ORDER BY cod_marca, marca
                )::integer AS brand_id
            FROM dw.dim_producto p
        ),
        filtered AS MATERIALIZED (
            SELECT
                v.factura_id,
                v.producto_id,
                p.category_id,
                p.brand_id,
                v.cantidad,
                v.total_linea
            FROM dw.fact_ventas v
            JOIN product_map p
                ON p.producto_id = v.producto_id
            JOIN dw.fact_factura f
                ON f.factura_id = v.factura_id
            JOIN dw.dim_fecha d
                ON d.fecha_id = f.fecha_id
            JOIN dw.dim_tienda t
                ON t.tienda_id = f.tienda_id
            JOIN dw.estados_venta_aprobados e
                ON e.estado = f.estado
            WHERE
                (p_start_date IS NULL OR d.fecha >= p_start_date)
                AND (p_end_date IS NULL OR d.fecha <= p_end_date)
                AND (p_city IS NULL OR t.municipio = p_city)
                AND (p_store IS NULL OR t.cod_tienda = p_store)
        ),
        -- Keep category and brand membership per invoice before counting.
        invoice_groups AS MATERIALIZED (
            SELECT
                array_agg(DISTINCT category_id) AS categories,
                array_agg(DISTINCT brand_id) AS brands
            FROM filtered
            GROUP BY factura_id
        ),
        product_totals AS MATERIALIZED (
            SELECT
                producto_id,
                SUM(cantidad) AS quantity,
                SUM(total_linea) AS sales,
                COUNT(DISTINCT factura_id) AS invoice_count
            FROM filtered
            GROUP BY producto_id
        ),
        product_details AS MATERIALIZED (
            SELECT
                p.*,
                a.quantity,
                a.sales,
                a.invoice_count
            FROM product_totals a
            JOIN product_map p
                ON p.producto_id = a.producto_id
        ),
        totals AS (
            SELECT
                COALESCE(SUM(sales), 0) AS sales,
                (
                    SELECT COUNT(*)
                    FROM invoice_groups
                ) AS invoice_count,
                COUNT(*) AS product_count,
                COALESCE(
                    SUM(quantity) FILTER (
                        WHERE unidad_medida = 'UND'
                    ), 0
                ) AS units,
                COALESCE(
                    SUM(sales) FILTER (
                        WHERE es_marca_propia IS TRUE
                    ), 0
                ) AS private_label_sales
            FROM product_details
        ),
        -- Count both dimension memberships from one pass over invoices.
        -- Array padding can only contribute to the discarded NULL groups.
        invoice_dimension_counts AS MATERIALIZED (
            SELECT
                g.category_id,
                g.brand_id,
                COUNT(*) AS invoice_count
            FROM invoice_groups i
            CROSS JOIN LATERAL unnest(i.categories, i.brands) AS g(category_id, brand_id)
            GROUP BY GROUPING SETS ((g.category_id), (g.brand_id))
        ),
        category_invoices AS (
            SELECT category_id, invoice_count
            FROM invoice_dimension_counts
            WHERE category_id IS NOT NULL
        ),
        brand_invoices AS (
            SELECT brand_id, invoice_count
            FROM invoice_dimension_counts
            WHERE brand_id IS NOT NULL
        ),
        categories AS (
            SELECT
                p.cod_categoria AS "categoryCode",
                COALESCE(p.categoria, 'Sin categoria') AS category,
                SUM(p.sales) AS sales,
                COUNT(*) AS "productCount",
                i.invoice_count AS "invoiceCount"
            FROM product_details p
            JOIN category_invoices i USING (category_id)
            GROUP BY
                p.category_id,
                p.cod_categoria,
                p.categoria,
                i.invoice_count
        ),
        brands AS (
            SELECT
                p.cod_marca AS "brandCode",
                COALESCE(p.marca, 'Sin marca') AS brand,
                SUM(p.sales) AS sales,
                COUNT(*) AS "productCount",
                i.invoice_count AS "invoiceCount"
            FROM product_details p
            JOIN brand_invoices i USING (brand_id)
            GROUP BY
                p.brand_id,
                p.cod_marca,
                p.marca,
                i.invoice_count
        ),
        products AS (
            SELECT
                sku,
                descripcion AS "productName",
                categoria AS category,
                marca AS brand,
                es_marca_propia AS "isPrivateLabel",
                unidad_medida AS "unitOfMeasure",
                quantity,
                sales,
                invoice_count AS "invoiceCount"
            FROM product_details
        ),
        quantities AS (
            SELECT
                unidad_medida AS "unitOfMeasure",
                SUM(quantity) AS quantity
            FROM product_details
            GROUP BY unidad_medida
        ),
        private_labels AS (
            SELECT
                CASE
                    WHEN es_marca_propia IS TRUE THEN 'private'
                    WHEN es_marca_propia IS FALSE THEN 'other'
                    ELSE 'unknown'
                END AS segment,
                SUM(sales) AS sales,
                COUNT(*) AS "productCount"
            FROM product_details
            GROUP BY es_marca_propia
        )
        SELECT jsonb_build_object(
            'summary', jsonb_build_object(
                'sales', totals.sales,
                'invoiceCount', totals.invoice_count,
                'productCount', totals.product_count,
                'units', totals.units,
                'unitsPerTicket',
                    COALESCE(
                        ROUND(
                            totals.units
                            / NULLIF(totals.invoice_count, 0),
                            3
                        ),
                        0
                    ),
                'privateLabelSales', totals.private_label_sales,
                'privateLabelShare',
                    CASE
                        WHEN totals.sales > 0 THEN
                            ROUND(
                                totals.private_label_sales
                                * 100 / totals.sales,
                                2
                            )
                        ELSE NULL
                    END
            ),
            'categories', COALESCE(
                (
                    SELECT jsonb_agg(
                        to_jsonb(c)
                        ORDER BY c.sales DESC, c."categoryCode"
                    )
                    FROM categories c
                ),
                '[]'::JSONB
            ),
            'brands', COALESCE(
                (
                    SELECT jsonb_agg(
                        to_jsonb(b)
                        ORDER BY b.sales DESC, b."brandCode"
                    )
                    FROM brands b
                ),
                '[]'::JSONB
            ),
            'products', COALESCE(
                (
                    SELECT jsonb_agg(
                        to_jsonb(p)
                        ORDER BY p.sales DESC, p.sku
                    )
                    FROM products p
                ),
                '[]'::JSONB
            ),
            'quantities', COALESCE(
                (
                    SELECT jsonb_agg(
                        to_jsonb(q)
                        ORDER BY q."unitOfMeasure"
                    )
                    FROM quantities q
                ),
                '[]'::JSONB
            ),
            'privateLabels', COALESCE(
                (
                    SELECT jsonb_agg(
                        to_jsonb(l)
                        ORDER BY l.segment
                    )
                    FROM private_labels l
                ),
                '[]'::JSONB
            )
        )
        FROM totals
    );
END;
$$;

CREATE OR REPLACE FUNCTION dw.payment_analytics(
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
            date_trunc('month', d.fecha::timestamp)::date AS month_start,
            f.total
        -- Date and store determine these filters. The invoice foreign keys
        -- already guarantee the hour and channel joined by the original view.
        FROM dw.fact_factura f
        JOIN dw.dim_fecha d ON d.fecha_id = f.fecha_id
        JOIN dw.dim_tienda t ON t.tienda_id = f.tienda_id
        JOIN dw.estados_venta_aprobados e
            ON e.estado = f.estado
        WHERE
            (p_start_date IS NULL OR d.fecha >= p_start_date)
            AND (p_end_date IS NULL OR d.fecha <= p_end_date)
            AND (p_city IS NULL OR t.municipio = p_city)
            AND (p_store IS NULL OR t.cod_tienda = p_store)
    ),
    -- One row per invoice and method. Repeated payments retain their
    -- original count and contribute their full numeric amount.
    invoice_methods AS MATERIALIZED (
        SELECT
            p.factura_id,
            p.medio_pago_id,
            f.month_start,
            SUM(p.valor) AS amount,
            COUNT(*) AS payment_count
        FROM approved_invoices f
        JOIN dw.fact_pagos p ON p.factura_id = f.factura_id
        GROUP BY p.factura_id, p.medio_pago_id, month_start
    ),
    invoice_payments AS (
        SELECT
            factura_id,
            COUNT(*) AS method_count,
            SUM(amount) AS amount
        FROM invoice_methods
        GROUP BY factura_id
    ),
    method_totals AS (
        SELECT
            medio_pago_id,
            SUM(amount) AS amount,
            SUM(payment_count)::bigint AS payment_count,
            COUNT(*) AS invoice_count
        FROM invoice_methods
        GROUP BY medio_pago_id
    ),
    methods AS (
        SELECT
            m.cod_medio_pago AS code,
            m.nombre AS name,
            m.tipo AS type,
            t.amount,
            t.payment_count,
            t.invoice_count,
            ROUND(t.amount / t.payment_count, 2) AS average_payment
        FROM method_totals t
        JOIN dw.dim_medio_pago m USING (medio_pago_id)
    ),
    totals AS (
        SELECT
            COALESCE(SUM(amount), 0) AS amount,
            COALESCE(SUM(payment_count), 0)::bigint AS payment_count,
            COUNT(*) AS method_count,
            COALESCE(ROUND(SUM(amount) / NULLIF(SUM(payment_count), 0), 2), 0)
                AS average_payment
        FROM methods
    ),
    monthly_totals AS (
        SELECT month_start, medio_pago_id,
            SUM(amount) AS amount,
            SUM(payment_count)::bigint AS payment_count
        FROM invoice_methods
        GROUP BY month_start, medio_pago_id
    ),
    monthly AS (
        SELECT
            TO_CHAR(t.month_start::timestamp, 'YYYY-MM') AS month,
            m.cod_medio_pago AS code,
            m.nombre AS name,
            SUM(t.amount) AS amount,
            SUM(t.payment_count)::bigint AS payment_count
        FROM monthly_totals t
        JOIN dw.dim_medio_pago m USING (medio_pago_id)
        GROUP BY 1, m.cod_medio_pago, m.nombre
    ),
    reconciliation AS (
        SELECT
            COUNT(*) AS invoice_count,
            COUNT(p.factura_id) AS paid_invoice_count,
            COUNT(*) FILTER (WHERE p.method_count >= 2) AS mixed_invoice_count,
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
            'invoiceCount', r.paid_invoice_count,
            'averagePayment', t.average_payment,
            'mixedInvoiceCount', r.mixed_invoice_count,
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

COMMIT;
