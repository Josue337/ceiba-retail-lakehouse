BEGIN;

CREATE FUNCTION dw.sales_temporal(
    p_start_date DATE,
    p_end_date DATE,
    p_city TEXT,
    p_store TEXT
)
RETURNS TABLE (
    granularity TEXT,
    period TEXT,
    weekday INTEGER,
    hour INTEGER,
    sales NUMERIC,
    invoice_count BIGINT
)
LANGUAGE plpgsql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM dw.estados_venta_aprobados
    ) THEN
        RAISE EXCEPTION 'Sales status policy is not configured';
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM dw.etl_publicaciones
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
            f.fecha AS sale_date,
            to_char(f.fecha, 'YYYY-MM') AS sale_month,
            f.dia_semana::INTEGER AS sale_weekday,
            f.hora::INTEGER AS sale_hour,
            f.total AS sale_total
        FROM dw.vw_facturas_analiticas f
        JOIN dw.estados_venta_aprobados e
            ON e.estado = f.estado
        WHERE
            (p_start_date IS NULL OR f.fecha >= p_start_date)
            AND (p_end_date IS NULL OR f.fecha <= p_end_date)
            AND (p_city IS NULL OR f.municipio = p_city)
            AND (p_store IS NULL OR f.cod_tienda = p_store)
    )
    SELECT
        CASE
            WHEN GROUPING(sale_date) = 0 THEN 'daily'
            WHEN GROUPING(sale_month) = 0 THEN 'monthly'
            WHEN GROUPING(sale_weekday) = 0 THEN 'heatmap'
            ELSE 'hourly'
        END,
        COALESCE(sale_date::TEXT, sale_month),
        sale_weekday,
        sale_hour,
        SUM(sale_total),
        COUNT(*)
    FROM filtered
    GROUP BY GROUPING SETS (
        (sale_date),
        (sale_month),
        (sale_hour),
        (sale_weekday, sale_hour)
    );
END;
$$;

REVOKE ALL ON FUNCTION dw.sales_temporal(
    DATE, DATE, TEXT, TEXT
) FROM PUBLIC;

GRANT EXECUTE ON FUNCTION dw.sales_temporal(
    DATE, DATE, TEXT, TEXT
) TO ceiba_api;

COMMIT;
