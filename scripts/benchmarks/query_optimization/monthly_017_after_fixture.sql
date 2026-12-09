-- The fixture was applied with the Gold lock and a pending G2 receipt/CURRENT.
SET LOCAL ROLE ceiba_etl;
UPDATE dw.dim_producto SET cod_categoria='D2353-017', categoria='Synthetic corrected category'
WHERE producto_id=1;
RESET ROLE;
DO $$
BEGIN
    IF (SELECT full_rebuild FROM dw_product_monthly.dirty) IS DISTINCT FROM true THEN
        RAISE EXCEPTION 'Dimension change did not force full rebuild';
    END IF;
END
$$;
CREATE TRIGGER fail_monthly_017 BEFORE INSERT ON dw_product_monthly.monthly
FOR EACH ROW EXECUTE FUNCTION pg_temp.fail_monthly_017();
DO $$
BEGIN
    BEGIN
        PERFORM dw_product_monthly.refresh_generation(2, repeat('6',64));
        RAISE EXCEPTION 'Expected injected error';
    EXCEPTION WHEN SQLSTATE 'P0170' THEN
        RAISE NOTICE '%', SQLERRM;
    END;
    IF EXISTS (SELECT *, xmin::text FROM dw_product_monthly.monthly
               EXCEPT ALL SELECT * FROM g1_rows)
       OR EXISTS (SELECT * FROM g1_rows EXCEPT ALL
                  SELECT *, xmin::text FROM dw_product_monthly.monthly)
       OR (SELECT to_jsonb(t) FROM dw_product_monthly.current t)
          IS DISTINCT FROM (SELECT monthly_current FROM g1_state)
       OR (SELECT full_rebuild FROM dw_product_monthly.dirty) IS DISTINCT FROM true THEN
        RAISE EXCEPTION 'Failed refresh changed aggregate state';
    END IF;
    RAISE NOTICE 'Failed refresh restored exact aggregate MVCC rows and auxiliary CURRENT';
END
$$;
ROLLBACK TO before_publication;

DO $$
BEGIN
    IF (SELECT to_jsonb(t) FROM dw_product_monthly.current t)
        IS DISTINCT FROM (SELECT monthly_current FROM g1_state)
       OR (SELECT to_jsonb(t) FROM dw_product_monthly.dirty t)
          IS DISTINCT FROM (SELECT dirty FROM g1_state)
       OR (SELECT to_jsonb(t) FROM dw.etl_gold_current t)
          IS DISTINCT FROM (SELECT gold_current FROM g1_state)
       OR (SELECT jsonb_agg(to_jsonb(t) ORDER BY t.execution_id) FROM dw.etl_publicaciones t)
          IS DISTINCT FROM (SELECT receipts FROM g1_state)
       OR (SELECT to_jsonb(t) FROM dw.fact_ventas t
           WHERE venta_id = (SELECT min(venta_id) FROM dw.fact_ventas WHERE venta_id>0))
          IS DISTINCT FROM (SELECT corrected FROM g1_state)
       OR EXISTS (SELECT FROM dw.fact_factura WHERE factura_id BETWEEN -1605 AND -1601)
       OR EXISTS (SELECT FROM dw.fact_ventas WHERE venta_id BETWEEN -1607 AND -1601)
       OR EXISTS (SELECT *, xmin::text FROM dw_product_monthly.monthly
                  EXCEPT ALL SELECT * FROM g1_rows)
       OR EXISTS (SELECT * FROM g1_rows EXCEPT ALL
                  SELECT *, xmin::text FROM dw_product_monthly.monthly) THEN
        RAISE EXCEPTION 'Outer rollback did not restore publication';
    END IF;
    RAISE NOTICE 'Publication rollback restored facts, receipt, both CURRENTs and dirty';
END
$$;
