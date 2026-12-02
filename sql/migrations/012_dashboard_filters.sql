BEGIN;

CREATE OR REPLACE FUNCTION dw.dashboard_filters()
RETURNS JSONB
LANGUAGE SQL
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $$
    SELECT jsonb_build_object(
        'cities',
        COALESCE(
            (
                SELECT jsonb_agg(city ORDER BY city)
                FROM (
                    SELECT DISTINCT municipio AS city
                    FROM dw.dim_tienda
                    WHERE municipio IS NOT NULL
                      AND btrim(municipio) <> ''
                ) AS cities
            ),
            '[]'::jsonb
        ),
        'stores',
        COALESCE(
            (
                SELECT jsonb_agg(
                    jsonb_build_object(
                        'id', cod_tienda,
                        'name', nombre,
                        'city', municipio
                    )
                    ORDER BY nombre, cod_tienda
                )
                FROM dw.dim_tienda
            ),
            '[]'::jsonb
        )
    );
$$;

REVOKE ALL ON FUNCTION dw.dashboard_filters()
FROM PUBLIC;

GRANT EXECUTE ON FUNCTION dw.dashboard_filters()
TO ceiba_api;

COMMIT;
