BEGIN;

CREATE FUNCTION dw.product_analytics(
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
        WITH filtered AS (
            SELECT
                v.factura_id,
                p.sku,
                p.descripcion,
                p.cod_categoria,
                p.categoria,
                p.cod_marca,
                p.marca,
                p.es_marca_propia,
                p.unidad_medida,
                v.cantidad,
                v.total_linea
            FROM dw.fact_ventas v
            JOIN dw.dim_producto p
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
                AND
                (p_end_date IS NULL OR d.fecha <= p_end_date)
                AND
                (p_city IS NULL OR t.municipio = p_city)
                AND
                (p_store IS NULL OR t.cod_tienda = p_store)
        ),
        totals AS (
            SELECT
                COALESCE(SUM(total_linea), 0) AS sales,
                COUNT(DISTINCT factura_id) AS invoice_count,
                COUNT(DISTINCT sku) AS product_count,
                COALESCE(
                    SUM(cantidad) FILTER (
                        WHERE unidad_medida = 'UND'
                    ), 0
                ) AS units,
                COALESCE(
                    SUM(total_linea) FILTER (
                        WHERE es_marca_propia IS TRUE
                    ), 0
                ) AS private_label_sales
            FROM filtered
        ),
        categories AS (
            SELECT
                cod_categoria AS "categoryCode",
                COALESCE(categoria, 'Sin categoria') AS category,
                SUM(total_linea) AS sales,
                COUNT(DISTINCT sku) AS "productCount",
                COUNT(DISTINCT factura_id) AS "invoiceCount"
            FROM filtered
            GROUP BY cod_categoria, categoria
        ),
        brands AS (
            SELECT
                cod_marca AS "brandCode",
                COALESCE(marca, 'Sin marca') AS brand,
                SUM(total_linea) AS sales,
                COUNT(DISTINCT sku) AS "productCount",
                COUNT(DISTINCT factura_id) AS "invoiceCount"
            FROM filtered
            GROUP BY cod_marca, marca
        ),
        products AS (
            SELECT
                sku,
                descripcion AS "productName",
                categoria AS category,
                marca AS brand,
                es_marca_propia AS "isPrivateLabel",
                unidad_medida AS "unitOfMeasure",
                SUM(cantidad) AS quantity,
                SUM(total_linea) AS sales,
                COUNT(DISTINCT factura_id) AS "invoiceCount"
            FROM filtered
            GROUP BY
                sku,
                descripcion,
                categoria,
                marca,
                es_marca_propia,
                unidad_medida
        ),
        quantities AS (
            SELECT
                unidad_medida AS "unitOfMeasure",
                SUM(cantidad) AS quantity
            FROM filtered
            GROUP BY unidad_medida
        ),
        private_labels AS (
            SELECT
                CASE
                    WHEN es_marca_propia IS TRUE
                        THEN 'private'
                    WHEN es_marca_propia IS FALSE
                        THEN 'other'
                    ELSE 'unknown'
                END AS segment,
                SUM(total_linea) AS sales,
                COUNT(DISTINCT sku) AS "productCount"
            FROM filtered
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

REVOKE ALL ON FUNCTION dw.product_analytics(
    DATE, DATE, TEXT, TEXT
) FROM PUBLIC;

GRANT EXECUTE ON FUNCTION dw.product_analytics(
    DATE, DATE, TEXT, TEXT
) TO ceiba_api;

COMMIT;
