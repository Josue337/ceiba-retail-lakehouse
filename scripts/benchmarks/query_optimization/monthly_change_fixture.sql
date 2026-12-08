-- Execute in a caller-owned synthetic publication transaction.
SELECT pg_advisory_xact_lock(2026120101::bigint);
SET LOCAL ROLE ceiba_etl;
INSERT INTO dw.fact_factura (
    factura_id, tienda_id, fecha_id, hora_id, canal_id, prefijo, numero,
    subtotal, descuento, iva, total, estado, updated_at, lote
) OVERRIDING SYSTEM VALUE
VALUES
    (-1601, 1, 20260901, 0, 1, 'D2343-016', 1, 6.67, 0, 0, 6.67, 'E', '2026-09-01', 'historical'),
    (-1602, 1, 20260902, 0, 1, 'D2343-016', 2, 4.99, 0, 0, 4.99, 'E', '2026-09-02', 'historical'),
    (-1603, 1, 20261003, 0, 1, 'D2343-016', 3, 50.00, 0, 0, 50.00, 'E', '2026-10-03', 'historical'),
    (-1604, 1, 20261004, 0, 1, 'D2343-016', 4, 99.00, 0, 0, 99.00, 'E', '2026-10-04', 'historical'),
    (-1605, 2, 20261004, 0, 1, 'D2343-016', 1, 4.32, 0, 0, 4.32, 'E', '2026-10-04', 'historical');
INSERT INTO dw.fact_ventas (
    venta_id, factura_id, producto_id, linea, cantidad, precio_unitario, iva_linea, total_linea
) OVERRIDING SYSTEM VALUE
VALUES
    (-1601, -1601, 1, 1, 1.125, 3.33, 0, 3.33),
    (-1602, -1601, 1, 2, 1.000, 3.34, 0, 3.34),
    (-1603, -1602, 1, 1, 2.000, 2.49, 0, 4.98),
    (-1604, -1603, 1, 1, 1.000, 50.00, 0, 50.00),
    (-1605, -1604, 1, 1, 1.000, 99.00, 0, 99.00),
    (-1606, -1605, 2, 1, 0.125, 8.08, 0, 1.01),
    (-1607, -1605, 1, 2, 1.000, 3.31, 0, 3.31);

UPDATE dw.fact_factura SET fecha_id = 20261004 WHERE factura_id = -1602;
UPDATE dw.fact_factura SET estado = 'A' WHERE factura_id = -1603;
UPDATE dw.fact_ventas SET total_linea = 4.99 WHERE venta_id = -1603;
UPDATE dw.fact_ventas SET total_linea = total_linea + 0.01
WHERE venta_id = (SELECT min(venta_id) FROM dw.fact_ventas WHERE venta_id > 0);
RESET ROLE;

-- Current runtime grants permit the merge, while a reviewed deletion is privileged.
DELETE FROM dw.fact_ventas WHERE venta_id = -1605;
DELETE FROM dw.fact_factura WHERE factura_id = -1604;

SET LOCAL ROLE ceiba_etl;
INSERT INTO dw.etl_publicaciones (execution_id, source_fingerprint, row_counts)
SELECT '00000000-0000-4000-8000-000000000016', repeat('6', 64),
    row_counts || jsonb_build_object(
        'fact_factura', (SELECT count(*) FROM dw.fact_factura),
        'fact_ventas', (SELECT count(*) FROM dw.fact_ventas)
    )
FROM dw.etl_publicaciones WHERE execution_id = '00000000-0000-4000-8000-000000000001';
UPDATE dw.etl_gold_current SET generation = 2, silver_generation = 2,
    silver_fingerprint = repeat('2', 64), source_fingerprint = repeat('6', 64),
    receipt_owner = '00000000000040008000000000000016'
WHERE singleton AND generation = 1;
RESET ROLE;
