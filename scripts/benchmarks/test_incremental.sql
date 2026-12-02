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

CREATE TEMP TABLE incoming_changes (
    factura_id integer PRIMARY KEY,
    estado varchar(1) NOT NULL,
    updated_at timestamp NOT NULL
) ON COMMIT DROP;

INSERT INTO incoming_changes
SELECT
    factura_id,
    'A',
    updated_at + INTERVAL '1 day'
FROM bench_optimized.fact_factura
WHERE factura_id BETWEEN 1 AND 10000
AND estado = 'E';

\echo === INCREMENTAL INPUT ===

SELECT COUNT(*) AS incoming_rows
FROM incoming_changes;

DO $$
DECLARE
    affected bigint;
BEGIN
    UPDATE bench_optimized.fact_factura f
    SET estado = s.estado,
        updated_at = s.updated_at
    FROM incoming_changes s
    WHERE f.factura_id = s.factura_id
      AND s.updated_at > f.updated_at;

    GET DIAGNOSTICS affected = ROW_COUNT;

    IF affected <> 9900 THEN
        RAISE EXCEPTION
            'Unexpected affected rows: %', affected;
    END IF;

    RAISE NOTICE
        'First execution: % rows updated', affected;

    UPDATE bench_optimized.fact_factura f
    SET estado = s.estado,
        updated_at = s.updated_at
    FROM incoming_changes s
    WHERE f.factura_id = s.factura_id
      AND s.updated_at > f.updated_at;

    GET DIAGNOSTICS affected = ROW_COUNT;

    IF affected <> 0 THEN
        RAISE EXCEPTION 'Idempotence failed';
    END IF;

    RAISE NOTICE
        'Replay: % rows updated', affected;

    UPDATE bench_optimized.fact_factura f
    SET estado = 'E',
        updated_at = s.updated_at - INTERVAL '2 days'
    FROM incoming_changes s
    WHERE f.factura_id = s.factura_id
      AND s.updated_at - INTERVAL '2 days'
          > f.updated_at;

    GET DIAGNOSTICS affected = ROW_COUNT;

    IF affected <> 0 THEN
        RAISE EXCEPTION 'Stale update accepted';
    END IF;

    RAISE NOTICE
        'Stale replay: % rows updated', affected;

    IF EXISTS (
        SELECT 1
        FROM incoming_changes s
        JOIN bench_optimized.fact_factura f
            USING (factura_id)
        WHERE f.estado IS DISTINCT FROM s.estado
           OR f.updated_at IS DISTINCT FROM s.updated_at
    ) THEN
        RAISE EXCEPTION 'Incremental validation failed';
    END IF;
END
$$;

ROLLBACK;

\echo === INCREMENTAL SIMULATION PASSED ===
