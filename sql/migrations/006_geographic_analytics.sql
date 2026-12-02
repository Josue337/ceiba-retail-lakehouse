BEGIN;

CREATE FUNCTION dw.sales_geography(
    p_start_date DATE,
    p_end_date DATE,
    p_city TEXT,
    p_store TEXT
)
RETURNS TABLE (
    store_id TEXT,
    store_name TEXT,
    municipality_code TEXT,
    city TEXT,
    department TEXT,
    region TEXT,
    store_format TEXT,
    latitude NUMERIC,
    longitude NUMERIC,
    area_m2 NUMERIC,
    sales NUMERIC,
    invoice_count BIGINT,
    average_ticket NUMERIC,
    sales_per_m2 NUMERIC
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
        RAISE EXCEPTION
            'Sales status policy is not configured';
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM dw.etl_publicaciones
    ) THEN
        RAISE EXCEPTION
            'Warehouse publication is unavailable';
    END IF;

    IF p_start_date IS NOT NULL
        AND p_end_date IS NOT NULL
        AND p_start_date > p_end_date
    THEN
        RAISE EXCEPTION 'Invalid date range';
    END IF;

    RETURN QUERY

    SELECT
        t.cod_tienda,
        t.nombre,
        t.cod_municipio_dane::TEXT,
        t.municipio,
        t.departamento,
        t.region,
        t.formato,
        t.latitud,
        t.longitud,
        t.area_venta_m2,
        SUM(f.total),
        COUNT(*),
        ROUND(AVG(f.total), 2),

        CASE
            WHEN t.area_venta_m2 > 0
            THEN ROUND(
                SUM(f.total) / t.area_venta_m2,
                2
            )
            ELSE NULL
        END

    FROM dw.vw_facturas_analiticas f

    JOIN dw.dim_tienda t
        ON t.cod_tienda = f.cod_tienda

    JOIN dw.estados_venta_aprobados e
        ON e.estado = f.estado

    WHERE
        (
            p_start_date IS NULL
            OR f.fecha >= p_start_date
        )
        AND (
            p_end_date IS NULL
            OR f.fecha <= p_end_date
        )
        AND (
            p_city IS NULL
            OR t.municipio = p_city
        )
        AND (
            p_store IS NULL
            OR t.cod_tienda = p_store
        )

    GROUP BY
        t.cod_tienda,
        t.nombre,
        t.cod_municipio_dane,
        t.municipio,
        t.departamento,
        t.region,
        t.formato,
        t.latitud,
        t.longitud,
        t.area_venta_m2

    ORDER BY
        SUM(f.total) DESC,
        t.cod_tienda;
END;
$$;

REVOKE ALL ON FUNCTION dw.sales_geography(
    DATE, DATE, TEXT, TEXT
) FROM PUBLIC;

GRANT EXECUTE ON FUNCTION dw.sales_geography(
    DATE, DATE, TEXT, TEXT
) TO ceiba_api;

COMMIT;
