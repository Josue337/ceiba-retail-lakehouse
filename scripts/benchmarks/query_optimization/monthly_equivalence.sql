\set ON_ERROR_STOP on
\timing on
BEGIN READ ONLY;
DO $$
DECLARE
    c record;
    actual jsonb;
BEGIN
    FOR c IN SELECT * FROM (VALUES
        ('all', NULL::date, NULL::date, NULL::text, NULL::text, true),
        ('complete months', '2025-04-01', '2026-05-31', NULL, NULL, true),
        ('start open', NULL, '2025-01-31', NULL, NULL, true),
        ('end open', '2026-08-01', NULL, NULL, NULL, true),
        ('partial', '2025-01-02', '2025-01-20', NULL, NULL, false),
        ('partial open', NULL, '2025-01-02', NULL, NULL, false),
        ('city', NULL, NULL, 'Synthetic city 1', NULL, false),
        ('store', NULL, NULL, NULL, 'TEST001', false),
        ('combined', '2025-01-01', '2025-03-31', 'Synthetic city 1', 'TEST001', false),
        ('empty', '2026-12-01', '2026-12-31', NULL, NULL, true)
    ) cases(label, start_date, end_date, city, store, expected_route)
    LOOP
        IF dw_product_monthly.can_serve(c.start_date, c.end_date, c.city, c.store)
            IS DISTINCT FROM c.expected_route THEN
            RAISE EXCEPTION 'Unexpected monthly route for %', c.label;
        END IF;
        actual := dw.product_analytics(c.start_date, c.end_date, c.city, c.store);
        IF actual IS DISTINCT FROM dw_product_monthly.product_analytics_015(
            c.start_date, c.end_date, c.city, c.store)
           OR actual IS DISTINCT FROM benchmark_reference.product_analytics(
            c.start_date, c.end_date, c.city, c.store) THEN
            RAISE EXCEPTION 'JSONB differs for %', c.label;
        END IF;
        RAISE NOTICE 'Equivalent JSONB and expected route for %', c.label;
    END LOOP;
END
$$;
ROLLBACK;

BEGIN;
DELETE FROM dw_product_monthly.monthly
WHERE (month, grain, item_key) = (
    SELECT month, grain, item_key FROM dw_product_monthly.monthly LIMIT 1
);
DO $$
BEGIN
    IF dw_product_monthly.can_serve(NULL, NULL, NULL, NULL) OR
       dw.product_analytics('2026-08-01', NULL, NULL, NULL) IS DISTINCT FROM
       dw_product_monthly.product_analytics_015('2026-08-01', NULL, NULL, NULL) THEN
        RAISE EXCEPTION 'Incomplete aggregate did not use exact fallback';
    END IF;
    IF has_schema_privilege('ceiba_api', 'dw_product_monthly', 'USAGE')
       OR has_table_privilege('ceiba_etl', 'dw_product_monthly.monthly', 'SELECT')
       OR has_table_privilege('ceiba_etl', 'dw_product_monthly.current', 'UPDATE')
       OR NOT has_function_privilege(
           'ceiba_etl', 'dw_product_monthly.refresh_generation(bigint,text)', 'EXECUTE')
       OR has_function_privilege(
           'ceiba_api', 'dw_product_monthly.refresh_generation(bigint,text)', 'EXECUTE') THEN
        RAISE EXCEPTION 'Unexpected monthly permissions';
    END IF;
END
$$;
SET LOCAL ROLE ceiba_api;
DO $$
BEGIN
    PERFORM dw.product_analytics('2026-12-01', '2026-12-31', NULL, NULL);
    BEGIN
        PERFORM dw_product_monthly.refresh_generation(1, repeat('1', 64));
        RAISE EXCEPTION 'API can refresh';
    EXCEPTION WHEN insufficient_privilege THEN NULL;
    END;
END
$$;
ROLLBACK;
