\set ON_ERROR_STOP on
\timing on

BEGIN;
DO $$
BEGIN
    IF current_database() <> 'ceiba_dw_benchmark' OR
       (SELECT count(*) FROM dw.fact_factura) <> 730000 OR
       (SELECT count(*) FROM dw.fact_ventas) <> 2665000 THEN
        RAISE EXCEPTION 'Expected the full synthetic benchmark';
    END IF;
END
$$;

-- The older synthetic fixture has a receipt but lacks a PostgreSQL CURRENT.
INSERT INTO dw.etl_gold_current (
    generation, silver_generation, silver_fingerprint, source_fingerprint,
    receipt_owner, manifest_reference, manifest_body
)
SELECT 1, 1, repeat('1', 64), source_fingerprint,
    replace(execution_id::text, '-', ''), '{}', '{}'
FROM dw.etl_publicaciones
WHERE execution_id = '00000000-0000-4000-8000-000000000001'
ON CONFLICT (singleton) DO NOTHING;

SELECT generation, source_fingerprint AS fingerprint
FROM dw.etl_gold_current WHERE singleton AND generation = 1 \gset

DO $$
BEGIN
    IF dw_product_monthly.can_serve(NULL, NULL, NULL, NULL) THEN
        RAISE EXCEPTION 'Incomplete initialization enabled the monthly route';
    END IF;
END
$$;

SET LOCAL ROLE ceiba_etl;
SELECT dw_product_monthly.refresh_generation(:'generation', :'fingerprint');
SELECT dw_product_monthly.refresh_generation(:'generation', :'fingerprint');
RESET ROLE;
DO $$
BEGIN
    IF NOT dw_product_monthly.can_serve(NULL, NULL, NULL, NULL) THEN
        RAISE EXCEPTION 'Generation 1 is unavailable';
    END IF;
END
$$;
COMMIT;
