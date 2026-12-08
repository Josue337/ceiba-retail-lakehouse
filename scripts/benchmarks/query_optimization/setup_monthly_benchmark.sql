\set ON_ERROR_STOP on
BEGIN;
DO $$
BEGIN
    IF current_database() <> 'ceiba_dw_benchmark' THEN
        RAISE EXCEPTION 'Synthetic benchmark required';
    END IF;
END
$$;
CREATE SCHEMA benchmark_monthly_016_reference;
DO $$
BEGIN
    EXECUTE replace(
        pg_get_functiondef('dw_product_monthly.product_analytics_015(date,date,text,text)'::regprocedure),
        'FUNCTION dw_product_monthly.product_analytics_015(',
        'FUNCTION benchmark_monthly_016_reference.product_analytics('
    );
    EXECUTE replace(
        pg_get_functiondef('dw.payment_analytics(date,date,text,text)'::regprocedure),
        'FUNCTION dw.payment_analytics(',
        'FUNCTION benchmark_monthly_016_reference.payment_analytics('
    );
END
$$;
REVOKE ALL ON SCHEMA benchmark_monthly_016_reference FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA benchmark_monthly_016_reference FROM PUBLIC;
GRANT USAGE ON SCHEMA benchmark_monthly_016_reference TO ceiba_api;
GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA benchmark_monthly_016_reference TO ceiba_api;
COMMIT;
