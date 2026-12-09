-- D23.5.3.C.3: sequential monthly reconstruction.
-- Preserve the installed 016 runtime contract.
BEGIN;

CREATE OR REPLACE FUNCTION dw_product_monthly.refresh_generation(p_generation bigint, p_fingerprint text)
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
    target_month date;
    target_months date[];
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

    -- Determine months without scanning the fact tables.
    IF rebuild_all THEN
        SELECT COALESCE(
            array_agg(DISTINCT date_trunc('month', fecha::timestamp)::date
                ORDER BY date_trunc('month', fecha::timestamp)::date),
            '{}'::date[]
        )
        INTO target_months
        FROM dw.dim_fecha;
    ELSE
        SELECT COALESCE(
            array_agg(DISTINCT m ORDER BY m),
            '{}'::date[]
        )
        INTO target_months
        FROM unnest(backlog.months) AS affected(m);
    END IF;

    -- All months remain inside the caller's transaction.
    FOREACH target_month IN ARRAY target_months LOOP
        INSERT INTO dw_product_monthly.monthly (month, grain, item_key, invoice_count, quantity, sales)
        WITH selected AS (
            SELECT d.fecha - (EXTRACT(DAY FROM d.fecha)::int - 1) AS month,
                v.producto_id, jsonb_build_array(p.cod_categoria, p.categoria)::text AS category_key,
                jsonb_build_array(p.cod_marca, p.marca)::text AS brand_key,
                f.factura_id, v.cantidad, v.total_linea
            FROM dw.dim_fecha d
            -- Keep the invoice lookup parameterized by the selected date.
            -- Flattening this join can scan the entire invoice table for every month.
            JOIN LATERAL (
                SELECT factura_id, tienda_id, estado
                FROM dw.fact_factura
                WHERE fecha_id = d.fecha_id
                OFFSET 0
            ) f ON true
            JOIN dw.fact_ventas v USING (factura_id)
            JOIN dw.dim_producto p USING (producto_id)
            JOIN dw.dim_tienda t ON t.tienda_id = f.tienda_id
            JOIN dw.estados_venta_aprobados e ON e.estado = f.estado
            WHERE d.fecha >= target_month
              AND d.fecha < (target_month + INTERVAL '1 month')::date
        )
        SELECT s.month, GROUPING(producto_id, category_key, brand_key)::smallint,
            COALESCE(producto_id::text, category_key, brand_key, '0'),
            count(DISTINCT factura_id),
            CASE WHEN GROUPING(producto_id) = 0 THEN sum(cantidad) END,
            CASE WHEN GROUPING(producto_id) = 0 THEN sum(total_linea) END
        FROM selected s
        GROUP BY s.month, GROUPING SETS ((producto_id), (category_key), (brand_key), ());
    END LOOP;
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

COMMIT;
