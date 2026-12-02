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

\echo === BEFORE UPDATE ===

SELECT estado, COUNT(*)
FROM bench_optimized.fact_factura
WHERE factura_id BETWEEN 1 AND 10000
GROUP BY estado
ORDER BY estado;

\echo === SIMULATING UPDATE ===

UPDATE bench_optimized.fact_factura
SET estado = 'A'
WHERE factura_id BETWEEN 1 AND 10000
AND estado = 'E';

\echo === DURING TRANSACTION ===

SELECT estado, COUNT(*)
FROM bench_optimized.fact_factura
WHERE factura_id BETWEEN 1 AND 10000
GROUP BY estado
ORDER BY estado;

ROLLBACK;

\echo === AFTER ROLLBACK ===

DO $$
BEGIN
    IF EXISTS (
        SELECT 1
        FROM bench_original.fact_factura o
        FULL JOIN bench_optimized.fact_factura n
            USING (factura_id)
        WHERE o.factura_id IS NULL
           OR n.factura_id IS NULL
           OR o.estado IS DISTINCT FROM n.estado
    ) THEN
        RAISE EXCEPTION 'Rollback validation failed';
    END IF;
END
$$;

SELECT estado, COUNT(*)
FROM bench_optimized.fact_factura
WHERE factura_id BETWEEN 1 AND 10000
GROUP BY estado
ORDER BY estado;

\echo === ROLLBACK VALIDATION PASSED ===
