BEGIN;

CREATE FUNCTION dw.lakehouse_status()
RETURNS JSONB
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$

WITH inventory AS (
    SELECT
        'dim_fecha'::text AS table_name,
        'dimension'::text AS table_type,
        COUNT(*) AS row_count
    FROM dw.dim_fecha

    UNION ALL

    SELECT 'dim_hora', 'dimension', COUNT(*)
    FROM dw.dim_hora

    UNION ALL

    SELECT 'dim_tienda', 'dimension', COUNT(*)
    FROM dw.dim_tienda

    UNION ALL

    SELECT 'dim_producto', 'dimension', COUNT(*)
    FROM dw.dim_producto

    UNION ALL

    SELECT 'dim_cliente', 'dimension', COUNT(*)
    FROM dw.dim_cliente

    UNION ALL

    SELECT 'dim_canal', 'dimension', COUNT(*)
    FROM dw.dim_canal

    UNION ALL

    SELECT 'dim_medio_pago', 'dimension', COUNT(*)
    FROM dw.dim_medio_pago

    UNION ALL

    SELECT 'dim_horario_tienda', 'dimension', COUNT(*)
    FROM dw.dim_horario_tienda

    UNION ALL

    SELECT 'fact_factura', 'fact', COUNT(*)
    FROM dw.fact_factura

    UNION ALL

    SELECT 'fact_ventas', 'fact', COUNT(*)
    FROM dw.fact_ventas

    UNION ALL

    SELECT 'fact_pagos', 'fact', COUNT(*)
    FROM dw.fact_pagos

    UNION ALL

    SELECT 'fact_metas', 'fact', COUNT(*)
    FROM dw.fact_metas
),

latest_publication AS (
    SELECT
        execution_id,
        published_at,
        row_counts
    FROM dw.etl_publicaciones
    ORDER BY published_at DESC, execution_id DESC
    LIMIT 1
),

recent_publications AS (
    SELECT
        execution_id,
        published_at,
        row_counts
    FROM dw.etl_publicaciones
    ORDER BY published_at DESC, execution_id DESC
    LIMIT 10
),

comparison AS (
    SELECT
        i.table_name,
        i.table_type,
        i.row_count,
        CASE
            WHEN jsonb_typeof(
                p.row_counts -> i.table_name
            ) = 'number'
            THEN (
                p.row_counts ->> i.table_name
            )::numeric
            ELSE NULL
        END AS published_rows
    FROM inventory i
    LEFT JOIN latest_publication p ON TRUE
),

summary AS (
    SELECT
        COUNT(*) FILTER (
            WHERE table_type = 'dimension'
        ) AS dimension_count,

        COUNT(*) FILTER (
            WHERE table_type = 'fact'
        ) AS fact_count,

        COALESCE(SUM(row_count), 0) AS total_rows,

        COALESCE(
            SUM(row_count) FILTER (
                WHERE table_type = 'dimension'
            ),
            0
        ) AS dimension_rows,

        COALESCE(
            SUM(row_count) FILTER (
                WHERE table_type = 'fact'
            ),
            0
        ) AS fact_rows,

        COUNT(*) FILTER (
            WHERE published_rows = row_count
        ) AS matching_tables,

        COUNT(*) FILTER (
            WHERE published_rows <> row_count
        ) AS mismatched_tables,

        COUNT(*) FILTER (
            WHERE published_rows IS NULL
        ) AS unverified_tables

    FROM comparison
)

SELECT jsonb_build_object(

    'checkedAt', CURRENT_TIMESTAMP,

    'summary', (
        SELECT jsonb_build_object(
            'dimensionCount', dimension_count,
            'factCount', fact_count,
            'tableCount', dimension_count + fact_count,
            'totalRows', total_rows,
            'dimensionRows', dimension_rows,
            'factRows', fact_rows,
            'matchingTables', matching_tables,
            'mismatchedTables', mismatched_tables,
            'unverifiedTables', unverified_tables,
            'publicationCount', (
                SELECT COUNT(*)
                FROM dw.etl_publicaciones
            )
        )
        FROM summary
    ),

    'inventory', COALESCE(
        (
            SELECT jsonb_agg(
                jsonb_build_object(
                    'tableName', table_name,
                    'tableType', table_type,
                    'rowCount', row_count,
                    'publishedRows', published_rows,
                    'difference',
                        row_count - published_rows,
                    'matchesPublication',
                        row_count = published_rows
                )
                ORDER BY table_type, table_name
            )
            FROM comparison
        ),
        '[]'::jsonb
    ),

    'latestPublication', (
        SELECT jsonb_build_object(
            'executionId', execution_id,
            'publishedAt', published_at
        )
        FROM latest_publication
    ),

    'publications', COALESCE(
        (
            SELECT jsonb_agg(
                jsonb_build_object(
                    'executionId', execution_id,
                    'publishedAt', published_at,
                    'rowCounts', row_counts
                )
                ORDER BY published_at DESC,
                         execution_id DESC
            )
            FROM recent_publications
        ),
        '[]'::jsonb
    ),

    'approvedSalesStates', COALESCE(
        (
            SELECT jsonb_agg(estado ORDER BY estado)
            FROM dw.estados_venta_aprobados
        ),
        '[]'::jsonb
    )
);

$function$;

REVOKE ALL
ON FUNCTION dw.lakehouse_status()
FROM PUBLIC;

GRANT EXECUTE
ON FUNCTION dw.lakehouse_status()
TO ceiba_api;

COMMIT;
