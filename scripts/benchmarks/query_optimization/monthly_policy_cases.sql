-- Run after the uncommitted generation 2 fixture.
\timing on

SAVEPOINT before_move;
SET LOCAL ROLE ceiba_etl;
UPDATE dw.fact_factura SET fecha_id = 20250201
WHERE factura_id = (SELECT min(factura_id) FROM dw.fact_factura WHERE fecha_id = 20250101);
RESET ROLE;
DO $$
BEGIN
    IF NOT (SELECT months @> ARRAY[DATE '2025-01-01', DATE '2025-02-01']
            FROM dw_product_monthly.dirty WHERE singleton) THEN
        RAISE EXCEPTION 'Invoice move did not track both months';
    END IF;
END
$$;
ROLLBACK TO SAVEPOINT before_move;

SAVEPOINT before_dimensions;
SET LOCAL ROLE ceiba_etl;
UPDATE dw.dim_producto SET cod_categoria = 'D2343-016', categoria = 'Synthetic corrected category',
    cod_marca = 'D2343-016', marca = 'Synthetic corrected brand', es_marca_propia = true
WHERE producto_id = 1;
RESET ROLE;
INSERT INTO dw.estados_venta_aprobados (estado) VALUES ('A');

DO $$
BEGIN
    IF NOT (SELECT full_rebuild FROM dw_product_monthly.dirty WHERE singleton) THEN
        RAISE EXCEPTION 'Dimension or policy change did not invalidate all periods';
    END IF;
END
$$;
SET LOCAL ROLE ceiba_etl;
SELECT dw_product_monthly.refresh_generation(2, repeat('6', 64));
RESET ROLE;

DO $$
DECLARE
    actual jsonb;
BEGIN
    actual := dw.product_analytics('2026-09-01', '2026-10-31', NULL, NULL);
    IF NOT dw_product_monthly.can_serve('2026-09-01', '2026-10-31', NULL, NULL)
       OR NOT actual @> '{
          "summary":{"sales":65.98,"invoiceCount":4},
          "categories":[{"categoryCode":"D2343-016","invoiceCount":4}],
          "brands":[{"brandCode":"D2343-016","invoiceCount":4}] }'
       OR actual IS DISTINCT FROM dw_product_monthly.product_analytics_015(
           '2026-09-01', '2026-10-31', NULL, NULL)
       OR actual IS DISTINCT FROM benchmark_reference.product_analytics(
           '2026-09-01', '2026-10-31', NULL, NULL) THEN
        RAISE EXCEPTION 'Global rebuild did not reconcile dimension and policy changes';
    END IF;
END
$$;
DELETE FROM dw.estados_venta_aprobados WHERE estado = 'A';
DO $$
BEGIN
    IF dw_product_monthly.can_serve(NULL, NULL, NULL, NULL) THEN
        RAISE EXCEPTION 'Changes after refresh failed to disable the route';
    END IF;
    BEGIN
        PERFORM dw_product_monthly.refresh_generation(2, repeat('6', 64));
        RAISE EXCEPTION 'Dirty current generation accepted';
    EXCEPTION WHEN raise_exception THEN
        IF SQLERRM <> 'Warehouse changed without advancing its generation' THEN
            RAISE;
        END IF;
    END;
END
$$;
ROLLBACK TO SAVEPOINT before_dimensions;
