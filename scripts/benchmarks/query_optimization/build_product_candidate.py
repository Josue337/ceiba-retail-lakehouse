from pathlib import Path

source = Path("sql/migrations/008_product_analytics.sql")
target = Path("/tmp/ceiba-d2343/product_candidate.sql")

original = source.read_text(encoding="utf-8")
original = original.replace(
    "CREATE FUNCTION dw.product_analytics",
    "CREATE OR REPLACE FUNCTION dw.product_analytics",
    1,
)

start = original.index("WITH filtered AS (")
end = original.index("SELECT jsonb_build_object(", start)

replacement = """
WITH product_map AS MATERIALIZED (
    SELECT
        p.*,
        DENSE_RANK() OVER (
            ORDER BY cod_categoria, categoria
        ) AS category_id,
        DENSE_RANK() OVER (
            ORDER BY cod_marca, marca
        ) AS brand_id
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
            SELECT COUNT(DISTINCT factura_id)
            FROM filtered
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
category_invoices AS (
    SELECT
        category_id,
        COUNT(DISTINCT factura_id) AS invoice_count
    FROM filtered
    GROUP BY category_id
),
brand_invoices AS (
    SELECT
        brand_id,
        COUNT(DISTINCT factura_id) AS invoice_count
    FROM filtered
    GROUP BY brand_id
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
"""

candidate = original[:start] + replacement + original[end:]

target.write_text(candidate, encoding="utf-8")

print(f"Candidate generated: {target}")
