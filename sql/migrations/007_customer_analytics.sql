BEGIN;

CREATE FUNCTION dw.customer_analytics(
    p_start_date DATE,
    p_end_date DATE,
    p_city TEXT,
    p_store TEXT
)
RETURNS TABLE (
    grouping_type TEXT,
    label TEXT,
    customer_count BIGINT,
    recurrent_count BIGINT,
    invoice_count BIGINT,
    sales NUMERIC
)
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

    RETURN QUERY

    WITH filtered AS (
        SELECT
            f.cliente_id,
            f.fecha,
            f.municipio,
            f.departamento,
            f.total
        FROM dw.vw_facturas_analiticas f
        JOIN dw.estados_venta_aprobados e
            ON e.estado = f.estado
        WHERE f.cliente_id IS NOT NULL
          AND (
              p_start_date IS NULL
              OR f.fecha >= p_start_date
          )
          AND (
              p_end_date IS NULL
              OR f.fecha <= p_end_date
          )
          AND (
              p_city IS NULL
              OR f.municipio = p_city
          )
          AND (
              p_store IS NULL
              OR f.cod_tienda = p_store
          )
    ),

    per_customer AS (
        SELECT
            cliente_id,
            COUNT(*) AS purchases,
            SUM(total) AS customer_sales
        FROM filtered
        GROUP BY cliente_id
    ),

    segmented AS (
        SELECT
            purchases,
            customer_sales,
            CASE
                WHEN purchases = 1 THEN '1'
                WHEN purchases <= 3 THEN '2-3'
                WHEN purchases <= 6 THEN '4-6'
                ELSE '7+'
            END AS segment
        FROM per_customer
    )

    SELECT
        'summary'::TEXT,
        'total'::TEXT,
        COUNT(*),
        COUNT(*) FILTER (WHERE purchases >= 2),
        COALESCE(SUM(purchases), 0)::BIGINT,
        COALESCE(SUM(customer_sales), 0)
    FROM per_customer

    UNION ALL

    SELECT
        'frequency'::TEXT,
        segment,
        COUNT(*),
        COUNT(*) FILTER (WHERE purchases >= 2),
        SUM(purchases)::BIGINT,
        SUM(customer_sales)
    FROM segmented
    GROUP BY segment

    UNION ALL

    SELECT
        'monthly'::TEXT,
        TO_CHAR(fecha, 'YYYY-MM'),
        COUNT(DISTINCT cliente_id),
        NULL::BIGINT,
        COUNT(*),
        SUM(total)
    FROM filtered
    GROUP BY TO_CHAR(fecha, 'YYYY-MM')

    UNION ALL

    SELECT
        'city'::TEXT,
        COALESCE(municipio, 'Sin municipio')
        || ' / ' ||
        COALESCE(departamento, 'Sin departamento'),
        COUNT(DISTINCT cliente_id),
        NULL::BIGINT,
        COUNT(*),
        SUM(total)
    FROM filtered
    GROUP BY municipio, departamento;

END;
$$;

REVOKE ALL ON FUNCTION dw.customer_analytics(
    DATE, DATE, TEXT, TEXT
) FROM PUBLIC;

GRANT EXECUTE ON FUNCTION dw.customer_analytics(
    DATE, DATE, TEXT, TEXT
) TO ceiba_api;

COMMIT;
