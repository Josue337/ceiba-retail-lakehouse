\set ON_ERROR_STOP on
\timing on

BEGIN;

DO $$
BEGIN
    IF current_database() <> 'ceiba_dw_benchmark' THEN
        RAISE EXCEPTION 'Benchmark database required';
    END IF;

    IF (SELECT COUNT(*) FROM dw.fact_factura) <> 730000
       OR (SELECT COUNT(*) FROM dw.fact_ventas) <> 2665000
       OR (SELECT COUNT(*) FROM dw.fact_pagos) <> 760000
    THEN
        RAISE EXCEPTION 'Unexpected benchmark dataset';
    END IF;
END
$$;

-- Distribute stores across 62 synthetic cities.
UPDATE dw.dim_tienda
SET
    municipio = 'Synthetic city ' ||
        ((tienda_id - 1) % 62 + 1),
    cod_municipio_dane = lpad(
        (90000 + (tienda_id - 1) % 62 + 1)::text,
        5,
        '0'
    );

-- Introduce different units of measure.
UPDATE dw.dim_producto
SET
    unidad_medida = CASE
        WHEN producto_id % 10 = 0 THEN 'KG'
        WHEN producto_id % 10 = 1 THEN 'LT'
        ELSE 'UND'
    END,
    es_granel = producto_id % 10 = 0;

-- Introduce nullable commercial attributes.
UPDATE dw.dim_producto
SET cod_marca = NULL,
    marca = NULL
WHERE producto_id % 37 = 0;

UPDATE dw.dim_producto
SET categoria = NULL
WHERE producto_id % 41 = 0;

UPDATE dw.dim_producto
SET es_marca_propia = NULL
WHERE producto_id % 43 = 0;

-- Generate genuine mixed payment methods.
UPDATE dw.fact_pagos
SET medio_pago_id = medio_pago_id % 7 + 1
WHERE secuencia = 2
  AND factura_id % 2 = 0;

-- Configure the approved invoice status.
INSERT INTO dw.estados_venta_aprobados (estado)
VALUES ('E')
ON CONFLICT DO NOTHING;

COMMIT;

ANALYZE;
