\set ON_ERROR_STOP on

BEGIN;

DO $$
DECLARE
    function_name text;
    definition text;
BEGIN
    IF current_database() <> 'ceiba_dw_benchmark' THEN
        RAISE EXCEPTION 'Benchmark database required';
    END IF;

    CREATE SCHEMA benchmark_reference;

    FOREACH function_name IN ARRAY ARRAY[
        'product_analytics',
        'payment_analytics'
    ]
    LOOP
        SELECT pg_get_functiondef(
            format(
                'dw.%I(date,date,text,text)',
                function_name
            )::regprocedure
        )
        INTO definition;

        definition := replace(
            definition,
            'CREATE OR REPLACE FUNCTION dw.',
            'CREATE OR REPLACE FUNCTION benchmark_reference.'
        );

        EXECUTE definition;

        EXECUTE format(
            'REVOKE ALL ON FUNCTION benchmark_reference.%I(date,date,text,text) FROM PUBLIC',
            function_name
        );

        EXECUTE format(
            'GRANT EXECUTE ON FUNCTION benchmark_reference.%I(date,date,text,text) TO ceiba_api',
            function_name
        );
    END LOOP;
END
$$;

REVOKE ALL ON SCHEMA benchmark_reference FROM PUBLIC;
GRANT USAGE ON SCHEMA benchmark_reference TO ceiba_api;

COMMIT;
