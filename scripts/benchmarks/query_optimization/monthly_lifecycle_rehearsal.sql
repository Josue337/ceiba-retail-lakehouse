-- Invoked inside the rollback-only lifecycle runner after the generation 2 tests.
DO $$
BEGIN
    IF current_database() <> 'ceiba_dw_benchmark'
       OR to_regnamespace('dw_product_monthly') IS NOT NULL
       OR NOT EXISTS (
           SELECT FROM dw.etl_gold_current WHERE generation = 2
               AND source_fingerprint = repeat('6', 64)
       ) THEN
        RAISE EXCEPTION 'Expected the reverted synthetic generation 2 fixture';
    END IF;
END
$$;
DELETE FROM dw.fact_ventas WHERE venta_id BETWEEN -1607 AND -1601;
DELETE FROM dw.fact_factura WHERE factura_id BETWEEN -1605 AND -1601;
UPDATE dw.fact_ventas SET total_linea = total_linea - 0.01
WHERE venta_id = (SELECT min(venta_id) FROM dw.fact_ventas WHERE venta_id > 0);
UPDATE dw.etl_gold_current g SET generation = 1, silver_generation = 1,
    silver_fingerprint = repeat('1', 64), source_fingerprint = r.source_fingerprint,
    receipt_owner = replace(r.execution_id::text, '-', '')
FROM dw.etl_publicaciones r
WHERE g.singleton AND r.execution_id = '00000000-0000-4000-8000-000000000001';
DELETE FROM dw.etl_publicaciones WHERE source_fingerprint = repeat('6', 64);
DO $$
BEGIN
    IF (SELECT count(*) FROM dw.fact_factura) <> 730000
       OR (SELECT count(*) FROM dw.fact_ventas) <> 2665000 THEN
        RAISE EXCEPTION 'Generation 1 fixture was not restored';
    END IF;
END
$$;
