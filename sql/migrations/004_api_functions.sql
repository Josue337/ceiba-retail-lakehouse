BEGIN;

CREATE TABLE dw.estados_venta_aprobados (
    estado VARCHAR(1) PRIMARY KEY
);

REVOKE ALL ON dw.estados_venta_aprobados FROM PUBLIC;

CREATE FUNCTION dw.sales_summary(
    p_start_date DATE,
    p_end_date DATE,
    p_city TEXT,
    p_store TEXT
)
RETURNS TABLE (
    total_sales NUMERIC,
    invoice_count BIGINT,
    average_ticket NUMERIC,
    customer_count BIGINT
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
        AND p_start_date > p_end_date
    THEN
        RAISE EXCEPTION 'Invalid date range';
    END IF;

    RETURN QUERY
    SELECT
        COALESCE(SUM(f.total), 0),
        COUNT(*),
        COALESCE(ROUND(AVG(f.total), 2), 0),
        COUNT(DISTINCT f.cliente_id)
    FROM dw.vw_facturas_analiticas f
    JOIN dw.estados_venta_aprobados e
        ON e.estado = f.estado
    WHERE
        (p_start_date IS NULL OR f.fecha >= p_start_date)
        AND (p_end_date IS NULL OR f.fecha <= p_end_date)
        AND (p_city IS NULL OR f.municipio = p_city)
        AND (p_store IS NULL OR f.cod_tienda = p_store);
END;
$$;

REVOKE ALL ON FUNCTION dw.sales_summary(
    DATE, DATE, TEXT, TEXT
) FROM PUBLIC;

GRANT USAGE ON SCHEMA dw TO ceiba_api;

GRANT EXECUTE ON FUNCTION dw.sales_summary(
    DATE, DATE, TEXT, TEXT
) TO ceiba_api;

COMMIT;
