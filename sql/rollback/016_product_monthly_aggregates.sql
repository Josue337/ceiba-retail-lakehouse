BEGIN;

DO $$
DECLARE
    relation text;
BEGIN
    IF NOT pg_try_advisory_xact_lock(2026120101::bigint) THEN
        RAISE EXCEPTION 'Another warehouse publication is running';
    END IF;
    EXECUTE replace(
        pg_get_functiondef('dw_product_monthly.product_analytics_015(date,date,text,text)'::regprocedure),
        'FUNCTION dw_product_monthly.product_analytics_015(', 'FUNCTION dw.product_analytics('
    );
    FOREACH relation IN ARRAY ARRAY[
        'fact_factura', 'fact_ventas', 'dim_fecha', 'dim_tienda',
        'dim_producto', 'estados_venta_aprobados'
    ] LOOP
        EXECUTE format('DROP TRIGGER product_monthly_insert ON dw.%I', relation);
        EXECUTE format('DROP TRIGGER product_monthly_update ON dw.%I', relation);
        EXECUTE format('DROP TRIGGER product_monthly_delete ON dw.%I', relation);
        EXECUTE format('DROP TRIGGER product_monthly_truncate ON dw.%I', relation);
    END LOOP;
END
$$;

DROP FUNCTION dw_product_monthly.can_serve(date, date, text, text);
DROP FUNCTION dw_product_monthly.render_products(date, date);
DROP FUNCTION dw_product_monthly.refresh_generation(bigint, text);
DROP FUNCTION dw_product_monthly.record_change();
DROP FUNCTION dw_product_monthly.product_analytics_015(date, date, text, text);
DROP TABLE dw_product_monthly.current, dw_product_monthly.dirty, dw_product_monthly.monthly;
DROP SCHEMA dw_product_monthly;

COMMIT;
