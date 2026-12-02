BEGIN;

CREATE OR REPLACE FUNCTION dw.target_analytics(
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
        RAISE EXCEPTION 'Approved sales policy unavailable';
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

    WITH selected_stores AS (
        SELECT
            tienda_id,
            cod_tienda,
            nombre,
            municipio
        FROM dw.dim_tienda
        WHERE
            (p_city IS NULL OR municipio = p_city)
            AND
            (p_store IS NULL OR cod_tienda = p_store)
    ),

    monthly_sales AS (
        SELECT
            f.tienda_id,
            date_trunc(
                'month',
                d.fecha::timestamp
            )::date AS month,
            SUM(f.total) AS sales,
            COUNT(*) AS invoice_count
        FROM dw.fact_factura f
        JOIN dw.dim_fecha d
            ON d.fecha_id = f.fecha_id
        JOIN selected_stores t
            ON t.tienda_id = f.tienda_id
        JOIN dw.estados_venta_aprobados e
            ON e.estado = f.estado
        WHERE
            (
                p_start_date IS NULL
                OR d.fecha >= p_start_date
            )
            AND
            (
                p_end_date IS NULL
                OR d.fecha <= p_end_date
            )
        GROUP BY
            f.tienda_id,
            date_trunc(
                'month',
                d.fecha::timestamp
            )::date
    ),

    monthly_targets AS (
        SELECT
            m.tienda_id,
            m.mes AS month,
            m.meta_venta AS target
        FROM dw.fact_metas m
        JOIN selected_stores t
            ON t.tienda_id = m.tienda_id
        WHERE
            (
                p_start_date IS NULL
                OR m.mes >= date_trunc(
                    'month',
                    p_start_date::timestamp
                )::date
            )
            AND
            (
                p_end_date IS NULL
                OR m.mes <= date_trunc(
                    'month',
                    p_end_date::timestamp
                )::date
            )
    ),

    combined AS (
        SELECT
            COALESCE(
                s.tienda_id,
                m.tienda_id
            ) AS tienda_id,

            COALESCE(
                s.month,
                m.month
            ) AS month,

            m.target,

            COALESCE(s.sales, 0) AS sales,

            COALESCE(
                s.invoice_count,
                0
            ) AS invoice_count

        FROM monthly_sales s

        FULL OUTER JOIN monthly_targets m
            ON m.tienda_id = s.tienda_id
            AND m.month = s.month
    ),

    classified AS (
        SELECT
            c.*,

            CASE
                WHEN c.target > 0 THEN TRUE
                ELSE FALSE
            END AS valid_target,

            (
                (
                    p_start_date IS NOT NULL
                    AND p_start_date > c.month
                )
                OR
                (
                    p_end_date IS NOT NULL
                    AND p_end_date <
                        (
                            c.month
                            + INTERVAL '1 month'
                            - INTERVAL '1 day'
                        )::date
                )
            ) AS partial_month

        FROM combined c
    ),

    evaluated AS (
        SELECT
            c.*,

            (
                c.valid_target
                AND NOT c.partial_month
            ) AS comparable,

            CASE
                WHEN NOT c.valid_target
                    THEN 'no_target'

                WHEN c.partial_month
                    THEN 'partial_period'

                WHEN c.sales >= c.target
                    THEN 'achieved'

                ELSE 'below_target'
            END AS status

        FROM classified c
    ),

    details AS (
        SELECT
            t.cod_tienda AS store_id,
            t.nombre AS store_name,
            t.municipio AS city,
            e.month,
            e.target,
            e.sales,
            e.invoice_count,
            e.valid_target,
            e.partial_month,
            e.comparable,
            e.status,

            CASE
                WHEN e.comparable
                THEN ROUND(
                    100 * e.sales / e.target,
                    2
                )
            END AS achievement,

            CASE
                WHEN e.comparable
                THEN e.sales - e.target
            END AS gap

        FROM evaluated e
        JOIN selected_stores t
            ON t.tienda_id = e.tienda_id
    ),

    store_totals AS (
        SELECT
            store_id,
            store_name,
            city,

            SUM(target) FILTER (
                WHERE comparable
            ) AS target,

            COALESCE(
                SUM(sales) FILTER (
                    WHERE comparable
                ),
                0
            ) AS comparable_sales,

            SUM(sales) AS total_sales,

            SUM(invoice_count) AS invoice_count,

            COUNT(*) FILTER (
                WHERE comparable
            ) AS comparable_months,

            COUNT(*) FILTER (
                WHERE NOT valid_target
            ) AS missing_target_months,

            COUNT(*) FILTER (
                WHERE partial_month
            ) AS partial_months

        FROM details

        GROUP BY
            store_id,
            store_name,
            city
    ),

    stores AS (
        SELECT
            s.*,

            CASE
                WHEN comparable_months > 0
                THEN ROUND(
                    100 * comparable_sales / target,
                    2
                )
            END AS achievement,

            CASE
                WHEN comparable_months > 0
                THEN comparable_sales - target
            END AS gap,

            CASE
                WHEN comparable_months = 0
                     AND partial_months > 0
                    THEN 'partial_period'

                WHEN comparable_months = 0
                    THEN 'no_target'

                WHEN comparable_sales >= target
                    THEN 'achieved'

                ELSE 'below_target'
            END AS status

        FROM store_totals s
    ),

    monthly AS (
        SELECT
            month,

            SUM(target) FILTER (
                WHERE comparable
            ) AS target,

            COALESCE(
                SUM(sales) FILTER (
                    WHERE comparable
                ),
                0
            ) AS comparable_sales,

            SUM(sales) AS total_sales,

            COUNT(*) FILTER (
                WHERE comparable
            ) AS comparable_stores,

            COUNT(*) FILTER (
                WHERE NOT valid_target
            ) AS missing_target_stores,

            BOOL_OR(partial_month) AS partial_month

        FROM details

        GROUP BY month
    ),

    totals AS (
        SELECT
            COALESCE(
                SUM(target) FILTER (
                    WHERE comparable
                ),
                0
            ) AS target,

            COALESCE(
                SUM(sales) FILTER (
                    WHERE comparable
                ),
                0
            ) AS comparable_sales,

            COALESCE(
                SUM(sales),
                0
            ) AS total_sales,

            COALESCE(
                SUM(sales) FILTER (
                    WHERE NOT valid_target
                ),
                0
            ) AS sales_without_target,

            COUNT(*) FILTER (
                WHERE comparable
            ) AS comparable_store_months,

            COUNT(*) FILTER (
                WHERE NOT valid_target
            ) AS missing_target_store_months,

            COUNT(*) FILTER (
                WHERE partial_month
            ) AS partial_store_months

        FROM details
    )

    SELECT jsonb_build_object(
        'summary',

        (
            SELECT jsonb_build_object(
                'totalTarget', t.target,

                'comparableSales',
                    t.comparable_sales,

                'totalSales',
                    t.total_sales,

                'salesWithoutTarget',
                    t.sales_without_target,

                'achievement',
                    CASE
                        WHEN t.target > 0
                        THEN ROUND(
                            100
                            * t.comparable_sales
                            / t.target,
                            2
                        )
                    END,

                'gap',
                    CASE
                        WHEN t.target > 0
                        THEN t.comparable_sales
                            - t.target
                    END,

                'storeCount',
                    (SELECT COUNT(*) FROM stores),

                'achievedStoreCount',
                    (
                        SELECT COUNT(*)
                        FROM stores
                        WHERE status = 'achieved'
                    ),

                'belowTargetStoreCount',
                    (
                        SELECT COUNT(*)
                        FROM stores
                        WHERE status = 'below_target'
                    ),

                'noTargetStoreCount',
                    (
                        SELECT COUNT(*)
                        FROM stores
                        WHERE status = 'no_target'
                    ),

                'partialStoreCount',
                    (
                        SELECT COUNT(*)
                        FROM stores
                        WHERE status = 'partial_period'
                    ),

                'comparableStoreMonths',
                    t.comparable_store_months,

                'missingTargetStoreMonths',
                    t.missing_target_store_months,

                'partialStoreMonths',
                    t.partial_store_months
            )

            FROM totals t
        ),

        'monthly',

        COALESCE(
            (
                SELECT jsonb_agg(
                    jsonb_build_object(
                        'month',
                            to_char(month, 'YYYY-MM'),

                        'target', target,

                        'comparableSales',
                            comparable_sales,

                        'totalSales',
                            total_sales,

                        'comparableStores',
                            comparable_stores,

                        'missingTargetStores',
                            missing_target_stores,

                        'partialMonth',
                            partial_month,

                        'achievement',
                            CASE
                                WHEN target > 0
                                THEN ROUND(
                                    100
                                    * comparable_sales
                                    / target,
                                    2
                                )
                            END
                    )
                    ORDER BY month
                )
                FROM monthly
            ),
            '[]'::jsonb
        ),

        'stores',

        COALESCE(
            (
                SELECT jsonb_agg(
                    jsonb_build_object(
                        'storeId', store_id,
                        'storeName', store_name,
                        'city', city,
                        'target', target,

                        'comparableSales',
                            comparable_sales,

                        'totalSales',
                            total_sales,

                        'invoiceCount',
                            invoice_count,

                        'comparableMonths',
                            comparable_months,

                        'missingTargetMonths',
                            missing_target_months,

                        'partialMonths',
                            partial_months,

                        'achievement',
                            achievement,

                        'gap', gap,

                        'status', status
                    )
                    ORDER BY
                        achievement DESC NULLS LAST,
                        store_id
                )
                FROM stores
            ),
            '[]'::jsonb
        ),

        'details',

        COALESCE(
            (
                SELECT jsonb_agg(
                    jsonb_build_object(
                        'storeId', store_id,
                        'storeName', store_name,
                        'city', city,

                        'month',
                            to_char(month, 'YYYY-MM'),

                        'target', target,
                        'sales', sales,

                        'invoiceCount',
                            invoice_count,

                        'validTarget',
                            valid_target,

                        'partialMonth',
                            partial_month,

                        'comparable',
                            comparable,

                        'achievement',
                            achievement,

                        'gap', gap,
                        'status', status
                    )
                    ORDER BY month, store_id
                )
                FROM details
            ),
            '[]'::jsonb
        ),

        'scope',

        jsonb_build_object(
            'startDate', p_start_date,
            'endDate', p_end_date,

            'completeMonthsOnly', TRUE,

            'hasPartialMonths',
                (
                    (
                        p_start_date IS NOT NULL
                        AND EXTRACT(
                            DAY FROM p_start_date
                        ) <> 1
                    )
                    OR
                    (
                        p_end_date IS NOT NULL
                        AND p_end_date <>
                            (
                                date_trunc(
                                    'month',
                                    p_end_date::timestamp
                                )
                                + INTERVAL '1 month'
                                - INTERVAL '1 day'
                            )::date
                    )
                ),

            'targetProration', FALSE
        )
    )
    INTO result;

    RETURN result;
END;
$function$;

REVOKE ALL ON FUNCTION dw.target_analytics(
    DATE, DATE, TEXT, TEXT
) FROM PUBLIC;

GRANT EXECUTE ON FUNCTION dw.target_analytics(
    DATE, DATE, TEXT, TEXT
) TO ceiba_api;

COMMIT;
