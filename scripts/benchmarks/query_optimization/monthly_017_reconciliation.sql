\set ON_ERROR_STOP on
\timing on

-- The validation runner can reuse this query inside its synthetic publication.
\if :{?monthly_017_caller_transaction}
\else
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
\endif

DO $reconciliation$
DECLARE
    target_month date;
    differences bigint;
    checked_months integer := 0;
BEGIN
    FOR target_month IN
        SELECT month
        FROM (
            SELECT DISTINCT
                date_trunc('month', fecha::timestamp)::date AS month
            FROM dw.dim_fecha

            UNION

            SELECT DISTINCT month
            FROM dw_product_monthly.monthly
        ) AS months
        ORDER BY month
    LOOP
        WITH source_rows AS MATERIALIZED (
            SELECT
                f.factura_id,
                v.producto_id,
                v.cantidad,
                v.total_linea,
                jsonb_build_array(
                    p.cod_categoria, p.categoria
                )::text AS category_key,
                jsonb_build_array(
                    p.cod_marca, p.marca
                )::text AS brand_key
            FROM dw.fact_factura f
            JOIN dw.dim_fecha d
                ON d.fecha_id = f.fecha_id
            JOIN dw.fact_ventas v
                ON v.factura_id = f.factura_id
            JOIN dw.dim_producto p
                ON p.producto_id = v.producto_id
            JOIN dw.dim_tienda t
                ON t.tienda_id = f.tienda_id
            JOIN dw.estados_venta_aprobados e
                ON e.estado = f.estado
            WHERE d.fecha >= target_month
              AND d.fecha <
                  (target_month + INTERVAL '1 month')::date
        ),
        expected AS (
            SELECT
                3::smallint AS grain,
                producto_id::text AS item_key,
                count(DISTINCT factura_id) AS invoice_count,
                sum(cantidad)::numeric AS quantity,
                sum(total_linea)::numeric AS sales
            FROM source_rows
            GROUP BY producto_id

            UNION ALL

            SELECT
                5::smallint,
                category_key,
                count(DISTINCT factura_id),
                NULL::numeric,
                NULL::numeric
            FROM source_rows
            GROUP BY category_key

            UNION ALL

            SELECT
                6::smallint,
                brand_key,
                count(DISTINCT factura_id),
                NULL::numeric,
                NULL::numeric
            FROM source_rows
            GROUP BY brand_key

            UNION ALL

            SELECT
                7::smallint,
                '0'::text,
                count(DISTINCT factura_id),
                NULL::numeric,
                NULL::numeric
            FROM source_rows
            HAVING count(*) > 0
        ),
        actual AS (
            SELECT
                grain,
                item_key,
                invoice_count,
                quantity::numeric,
                sales::numeric
            FROM dw_product_monthly.monthly
            WHERE month = target_month
        ),
        missing AS (
            SELECT * FROM expected
            EXCEPT ALL
            SELECT * FROM actual
        ),
        unexpected AS (
            SELECT * FROM actual
            EXCEPT ALL
            SELECT * FROM expected
        )
        SELECT
            (SELECT count(*) FROM missing)
            + (SELECT count(*) FROM unexpected)
        INTO differences;

        IF differences <> 0 THEN
            RAISE EXCEPTION
                'Monthly reconciliation failed: month=%, differences=%',
                target_month, differences;
        END IF;

        checked_months := checked_months + 1;

        RAISE NOTICE
            'Month %: PASS, differences=0',
            target_month;
    END LOOP;

    RAISE NOTICE
        'RECONCILIATION PASS: months=%, differences=0',
        checked_months;
END
$reconciliation$;

\if :{?monthly_017_caller_transaction}
\else
ROLLBACK;
\endif
