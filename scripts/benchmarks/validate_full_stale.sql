\set ON_ERROR_STOP on
\timing on

BEGIN;

DO $$
BEGIN
    IF current_database() <> 'ceiba_dw_benchmark' THEN
        RAISE EXCEPTION 'Benchmark database required';
    END IF;
END
$$;

SET LOCAL search_path TO bench_full_optimized, pg_catalog;

SELECT pg_advisory_xact_lock(2026120290);

CREATE TEMP TABLE stale_invoices
ON COMMIT DROP AS
SELECT
    tienda_id,
    prefijo,
    numero,
    'E'::varchar(1) AS estado,
    TIMESTAMP '2026-08-30 13:00:00' AS updated_at
FROM fact_factura
WHERE factura_id BETWEEN 1 AND 101
  AND factura_id <> 100;

DO $$
DECLARE
    affected bigint;
BEGIN
    IF (SELECT count(*) FROM stale_invoices) <> 100 THEN
        RAISE EXCEPTION 'Unexpected stale input count';
    END IF;

    UPDATE fact_factura f
    SET estado = s.estado,
        updated_at = s.updated_at
    FROM stale_invoices s
    WHERE f.tienda_id = s.tienda_id
      AND f.prefijo = s.prefijo
      AND f.numero = s.numero
      AND s.updated_at > f.updated_at;

    GET DIAGNOSTICS affected = ROW_COUNT;

    IF affected <> 0 THEN
        RAISE EXCEPTION 'Stale version accepted';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM stale_invoices s
        LEFT JOIN fact_factura f
          ON f.tienda_id = s.tienda_id
         AND f.prefijo = s.prefijo
         AND f.numero = s.numero
        WHERE f.factura_id IS NULL
           OR f.estado IS DISTINCT FROM 'A'
           OR f.updated_at IS DISTINCT FROM
              TIMESTAMP '2026-08-31 13:00:00'
    ) THEN
        RAISE EXCEPTION 'Current invoice state changed';
    END IF;

    RAISE NOTICE 'Stale input rows: 100';
    RAISE NOTICE 'Affected warehouse rows: %', affected;
    RAISE NOTICE 'Current invoice states preserved';
END
$$;

COMMIT;

\echo === STALE VERSION PROTECTION PASSED ===
