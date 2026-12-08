BEGIN;

CREATE SCHEMA dw_product_monthly;
REVOKE ALL ON SCHEMA dw_product_monthly FROM PUBLIC;

-- Preserve the installed 015 body while retaining the endpoint's OID and ACL.
DO $$
DECLARE
    endpoint regprocedure := 'dw.product_analytics(date,date,text,text)'::regprocedure;
    definition text;
BEGIN
    SELECT pg_get_functiondef(oid) INTO STRICT definition
    FROM pg_proc
    WHERE oid = endpoint AND proowner = current_user::regrole
      AND strpos(prosrc, 'invoice_dimension_counts AS MATERIALIZED') > 0;
    EXECUTE replace(definition, 'FUNCTION dw.product_analytics(',
        'FUNCTION dw_product_monthly.product_analytics_015(');
END
$$;

CREATE TABLE dw_product_monthly.monthly (
    month date NOT NULL CHECK (EXTRACT(DAY FROM month) = 1),
    grain smallint NOT NULL CHECK (grain IN (3, 5, 6, 7)),
    item_key text COLLATE "C" NOT NULL CHECK (item_key <> ''),
    invoice_count bigint NOT NULL CHECK (invoice_count > 0),
    quantity numeric,
    sales numeric,
    PRIMARY KEY (month, grain, item_key),
    CHECK ((grain = 7) = (item_key = '0')),
    CHECK ((grain = 3 AND quantity IS NOT NULL AND sales IS NOT NULL)
        OR (grain <> 3 AND quantity IS NULL AND sales IS NULL))
);

CREATE TABLE dw_product_monthly.current (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    generation bigint NOT NULL CHECK (generation > 0),
    source_fingerprint varchar(64) NOT NULL REFERENCES dw.etl_publicaciones(source_fingerprint),
    execution_id uuid NOT NULL REFERENCES dw.etl_publicaciones(execution_id),
    aggregate_rows bigint NOT NULL CHECK (aggregate_rows >= 0),
    refreshed_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE dw_product_monthly.dirty (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    full_rebuild boolean NOT NULL DEFAULT false,
    months date[] NOT NULL DEFAULT '{}'
);
INSERT INTO dw_product_monthly.dirty DEFAULT VALUES;

CREATE FUNCTION dw_product_monthly.record_change()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
    changes text;
    source text;
    affected date[];
    missing boolean;
BEGIN
    IF TG_OP = 'TRUNCATE' THEN
        UPDATE dw_product_monthly.dirty SET full_rebuild = true WHERE singleton;
        RETURN NULL;
    END IF;

    changes := CASE TG_OP
        WHEN 'INSERT' THEN 'new_rows'
        WHEN 'DELETE' THEN 'old_rows'
    END;
    IF TG_TABLE_NAME NOT IN ('fact_factura', 'fact_ventas') THEN
        IF TG_OP = 'UPDATE' THEN
            EXECUTE 'SELECT EXISTS (SELECT FROM new_rows UNION ALL SELECT FROM old_rows)'
                INTO missing;
        ELSE
            EXECUTE format('SELECT EXISTS (SELECT FROM %I)', changes) INTO missing;
        END IF;
        IF missing THEN
            UPDATE dw_product_monthly.dirty SET full_rebuild = true WHERE singleton;
        END IF;
        RETURN NULL;
    END IF;

    source := CASE TG_TABLE_NAME WHEN 'fact_factura' THEN 'fecha_id' ELSE 'factura_id' END;
    IF TG_OP = 'UPDATE' THEN
        changes := format('SELECT %1$I FROM old_rows UNION SELECT %1$I FROM new_rows', source);
    ELSE
        changes := format('SELECT DISTINCT %I FROM %I', source, changes);
    END IF;

    EXECUTE format(
        'SELECT array_agg(DISTINCT d.fecha - (EXTRACT(DAY FROM d.fecha)::int - 1))
             FILTER (WHERE d.fecha IS NOT NULL), COALESCE(bool_or(d.fecha IS NULL), false)
         FROM (%s) affected %s LEFT JOIN dw.dim_fecha d ON d.fecha_id = %s',
        changes,
        CASE TG_TABLE_NAME WHEN 'fact_ventas'
            THEN 'LEFT JOIN dw.fact_factura f ON f.factura_id = affected.factura_id' ELSE '' END,
        CASE TG_TABLE_NAME WHEN 'fact_ventas' THEN 'f.fecha_id' ELSE 'affected.fecha_id' END
    ) INTO affected, missing;

    IF missing OR affected IS NOT NULL THEN
        UPDATE dw_product_monthly.dirty
        SET full_rebuild = full_rebuild OR missing,
            months = ARRAY(SELECT DISTINCT unnest(months || COALESCE(affected, '{}'::date[])))
        WHERE singleton;
    END IF;
    RETURN NULL;
END
$$;

-- Statement transition tables coalesce bulk writes proven by the database.
DO $$
DECLARE
    relation text;
BEGIN
    FOREACH relation IN ARRAY ARRAY[
        'fact_factura', 'fact_ventas', 'dim_fecha', 'dim_tienda',
        'dim_producto', 'estados_venta_aprobados'
    ] LOOP
        EXECUTE format('CREATE TRIGGER product_monthly_insert AFTER INSERT ON dw.%I
            REFERENCING NEW TABLE AS new_rows FOR EACH STATEMENT
            EXECUTE FUNCTION dw_product_monthly.record_change()', relation);
        EXECUTE format('CREATE TRIGGER product_monthly_update AFTER UPDATE ON dw.%I
            REFERENCING OLD TABLE AS old_rows NEW TABLE AS new_rows FOR EACH STATEMENT
            EXECUTE FUNCTION dw_product_monthly.record_change()', relation);
        EXECUTE format('CREATE TRIGGER product_monthly_delete AFTER DELETE ON dw.%I
            REFERENCING OLD TABLE AS old_rows FOR EACH STATEMENT
            EXECUTE FUNCTION dw_product_monthly.record_change()', relation);
        EXECUTE format('CREATE TRIGGER product_monthly_truncate AFTER TRUNCATE ON dw.%I
            FOR EACH STATEMENT EXECUTE FUNCTION dw_product_monthly.record_change()', relation);
    END LOOP;
END
$$;

CREATE FUNCTION dw_product_monthly.refresh_generation(p_generation bigint, p_fingerprint text)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
    published_execution uuid;
    active dw_product_monthly.current%ROWTYPE;
    backlog dw_product_monthly.dirty%ROWTYPE;
    rebuild_all boolean;
    result_rows bigint;
    stored_rows bigint;
    months_rebuilt integer;
BEGIN
    IF p_generation IS NULL OR p_generation <= 0
       OR p_fingerprint IS NULL OR p_fingerprint !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'Invalid aggregate publication identity';
    END IF;
    IF current_setting('transaction_isolation') <> 'read committed' THEN
        RAISE EXCEPTION 'Monthly aggregation requires READ COMMITTED';
    END IF;
    IF NOT pg_try_advisory_xact_lock(2026120101::bigint) THEN
        RAISE EXCEPTION 'Another warehouse publication is running';
    END IF;

    -- Stabilize inputs even if a maintenance session writes outside the publisher.
    LOCK TABLE dw.dim_fecha, dw.dim_tienda, dw.dim_producto, dw.estados_venta_aprobados,
        dw.fact_factura, dw.fact_ventas IN SHARE MODE;
    SELECT r.execution_id INTO STRICT published_execution
    FROM dw.etl_gold_current g
    JOIN dw.etl_publicaciones r USING (source_fingerprint)
    WHERE g.singleton AND g.generation = p_generation AND g.source_fingerprint = p_fingerprint
      AND r.execution_id = g.receipt_owner::uuid
    FOR SHARE OF g;
    SELECT * INTO STRICT backlog FROM dw_product_monthly.dirty WHERE singleton FOR UPDATE;
    SELECT * INTO active FROM dw_product_monthly.current WHERE singleton;

    IF active.generation > p_generation OR
       (active.generation = p_generation AND active.source_fingerprint <> p_fingerprint) THEN
        RAISE EXCEPTION 'Obsolete or conflicting aggregate generation';
    END IF;

    SELECT count(*) INTO stored_rows FROM dw_product_monthly.monthly;
    IF active.generation = p_generation THEN
        IF backlog.full_rebuild OR cardinality(backlog.months) <> 0 THEN
            RAISE EXCEPTION 'Warehouse changed without advancing its generation';
        END IF;
        IF active.execution_id <> published_execution OR active.aggregate_rows <> stored_rows THEN
            RAISE EXCEPTION 'Current aggregate metadata is inconsistent';
        END IF;
        RETURN jsonb_build_object('status', 'already_current', 'generation', p_generation,
            'rows', stored_rows, 'months_rebuilt', 0);
    END IF;
    IF active.generation IS NULL AND p_generation = 1
       AND (backlog.full_rebuild OR cardinality(backlog.months) <> 0) THEN
        RAISE EXCEPTION 'Generation 1 changed after aggregate initialization was prepared';
    END IF;

    rebuild_all := active.generation IS NULL OR active.generation <> p_generation - 1
        OR backlog.full_rebuild OR active.aggregate_rows <> stored_rows;
    IF rebuild_all THEN
        DELETE FROM dw_product_monthly.monthly;
    ELSE
        DELETE FROM dw_product_monthly.monthly WHERE month = ANY(backlog.months);
    END IF;

    IF rebuild_all OR cardinality(backlog.months) > 0 THEN
        INSERT INTO dw_product_monthly.monthly (month, grain, item_key, invoice_count, quantity, sales)
        WITH selected AS (
            SELECT d.fecha - (EXTRACT(DAY FROM d.fecha)::int - 1) AS month,
                v.producto_id, jsonb_build_array(p.cod_categoria, p.categoria)::text AS category_key,
                jsonb_build_array(p.cod_marca, p.marca)::text AS brand_key,
                f.factura_id, v.cantidad, v.total_linea
            FROM dw.dim_fecha d
            JOIN dw.fact_factura f USING (fecha_id)
            JOIN dw.fact_ventas v USING (factura_id)
            JOIN dw.dim_producto p USING (producto_id)
            JOIN dw.dim_tienda t ON t.tienda_id = f.tienda_id
            JOIN dw.estados_venta_aprobados e ON e.estado = f.estado
            WHERE rebuild_all OR d.fecha - (EXTRACT(DAY FROM d.fecha)::int - 1) = ANY(backlog.months)
        )
        SELECT s.month, GROUPING(producto_id, category_key, brand_key)::smallint,
            COALESCE(producto_id::text, category_key, brand_key, '0'),
            count(DISTINCT factura_id),
            CASE WHEN GROUPING(producto_id) = 0 THEN sum(cantidad) END,
            CASE WHEN GROUPING(producto_id) = 0 THEN sum(total_linea) END
        FROM selected s
        GROUP BY s.month, GROUPING SETS ((producto_id), (category_key), (brand_key), ());
    END IF;
    SELECT count(*), count(*) FILTER (WHERE grain = 7) INTO result_rows, months_rebuilt
    FROM dw_product_monthly.monthly;
    IF NOT rebuild_all THEN
        months_rebuilt := cardinality(backlog.months);
    END IF;

    IF pg_total_relation_size('dw_product_monthly.monthly')
       + pg_total_relation_size('dw_product_monthly.current')
       + pg_total_relation_size('dw_product_monthly.dirty') > 104857600 THEN
        RAISE EXCEPTION 'Monthly aggregates exceed 100 MiB';
    END IF;

    INSERT INTO dw_product_monthly.current (
        singleton, generation, source_fingerprint, execution_id, aggregate_rows
    ) VALUES (true, p_generation, p_fingerprint, published_execution, result_rows)
    ON CONFLICT (singleton) DO UPDATE SET
        generation = EXCLUDED.generation, source_fingerprint = EXCLUDED.source_fingerprint,
        execution_id = EXCLUDED.execution_id, aggregate_rows = EXCLUDED.aggregate_rows,
        refreshed_at = EXCLUDED.refreshed_at;
    UPDATE dw_product_monthly.dirty SET full_rebuild = false, months = '{}' WHERE singleton;

    RETURN jsonb_build_object('status', CASE WHEN rebuild_all THEN 'rebuilt' ELSE 'incremental' END,
        'generation', p_generation, 'rows', result_rows, 'months_rebuilt', months_rebuilt);
END
$$;



CREATE FUNCTION dw_product_monthly.render_products(p_start_date date, p_end_date date)
RETURNS jsonb
LANGUAGE sql
STABLE
SET search_path = pg_catalog, pg_temp
RETURN (
        WITH filtered AS MATERIALIZED (
            SELECT *
            FROM dw_product_monthly.monthly
            WHERE (p_start_date IS NULL OR month >= p_start_date)
              AND (p_end_date IS NULL OR month <= p_end_date)
        ),
        product_map AS MATERIALIZED (
            SELECT p.*, jsonb_build_array(p.cod_categoria, p.categoria)::text AS category_key,
                jsonb_build_array(p.cod_marca, p.marca)::text AS brand_key
            FROM dw.dim_producto p
        ),
        product_totals AS (
            SELECT item_key::bigint AS producto_id, SUM(quantity) AS quantity,
                SUM(sales) AS sales, SUM(invoice_count)::bigint AS invoice_count
            FROM filtered WHERE grain = 3
            GROUP BY item_key
        ),
        category_invoices AS (
            SELECT item_key AS category_key, SUM(invoice_count)::bigint AS invoice_count
            FROM filtered WHERE grain = 5
            GROUP BY item_key
        ),
        brand_invoices AS (
            SELECT item_key AS brand_key, SUM(invoice_count)::bigint AS invoice_count
            FROM filtered WHERE grain = 6
            GROUP BY item_key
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
                    SELECT COALESCE(SUM(invoice_count), 0)::bigint
                    FROM filtered WHERE grain = 7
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
        categories AS (
            SELECT
                p.cod_categoria AS "categoryCode",
                COALESCE(p.categoria, 'Sin categoria') AS category,
                SUM(p.sales) AS sales,
                COUNT(*) AS "productCount",
                i.invoice_count AS "invoiceCount"
            FROM product_details p
            JOIN category_invoices i USING (category_key)
            GROUP BY
                p.category_key,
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
            JOIN brand_invoices i USING (brand_key)
            GROUP BY
                p.brand_key,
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

CREATE FUNCTION dw_product_monthly.can_serve(
    p_start_date date, p_end_date date, p_city text, p_store text
)
RETURNS boolean
LANGUAGE plpgsql
STABLE
SET search_path = pg_catalog, pg_temp
AS $$
BEGIN
    IF p_city IS NOT NULL OR p_store IS NOT NULL OR p_start_date > p_end_date THEN
        RETURN false;
    END IF;
    IF p_start_date IS NOT NULL AND EXTRACT(DAY FROM p_start_date) IS DISTINCT FROM 1 THEN
        RETURN false;
    END IF;
    IF p_end_date IS NOT NULL THEN
        IF NOT isfinite(p_end_date) OR p_end_date > DATE '9999-12-31' THEN
            RETURN false;
        END IF;
        IF EXTRACT(DAY FROM p_end_date + 1) <> 1 THEN
            RETURN false;
        END IF;
    END IF;

    RETURN EXISTS (
        SELECT 1
        FROM dw.etl_gold_current g
        JOIN dw.etl_publicaciones r USING (source_fingerprint)
        JOIN dw_product_monthly.current a USING (generation, source_fingerprint, execution_id)
        JOIN dw_product_monthly.dirty d ON d.singleton
        WHERE g.singleton AND a.singleton AND r.execution_id = g.receipt_owner::uuid
          AND NOT d.full_rebuild AND cardinality(d.months) = 0
          AND a.aggregate_rows = (SELECT COUNT(*) FROM dw_product_monthly.monthly)
          AND EXISTS (SELECT FROM dw.estados_venta_aprobados)
    );
END
$$;

CREATE OR REPLACE FUNCTION dw.product_analytics(
    p_start_date date, p_end_date date, p_city text, p_store text
)
RETURNS jsonb
LANGUAGE plpgsql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $$
BEGIN
    IF dw_product_monthly.can_serve(p_start_date, p_end_date, p_city, p_store) THEN
        RETURN dw_product_monthly.render_products(p_start_date, p_end_date);
    END IF;
    RETURN dw_product_monthly.product_analytics_015(p_start_date, p_end_date, p_city, p_store);
END
$$;

REVOKE ALL ON ALL TABLES IN SCHEMA dw_product_monthly FROM PUBLIC, ceiba_api, ceiba_etl;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA dw_product_monthly FROM PUBLIC, ceiba_api, ceiba_etl;
GRANT USAGE ON SCHEMA dw_product_monthly TO ceiba_etl;
GRANT EXECUTE ON FUNCTION dw_product_monthly.refresh_generation(bigint, text) TO ceiba_etl;

COMMIT;
