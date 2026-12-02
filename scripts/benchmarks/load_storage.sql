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

SET LOCAL search_path TO :"target_schema", pg_catalog;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM dim_cliente)
       OR EXISTS (SELECT 1 FROM fact_factura)
       OR EXISTS (SELECT 1 FROM fact_ventas)
       OR EXISTS (SELECT 1 FROM fact_pagos)
    THEN
        RAISE EXCEPTION 'Benchmark tables must be empty';
    END IF;
END
$$;

\echo === GENERATING CUSTOMERS ===

\if :optimized
INSERT INTO dim_cliente
    (cliente_id, cliente_hash, cod_municipio_dane, genero)
OVERRIDING SYSTEM VALUE
SELECT
    i,
    sha256(convert_to('synthetic-' || i, 'UTF8')),
    '11001',
    CASE WHEN i % 2 = 0 THEN 'M' ELSE 'F' END
FROM generate_series(1, 125000) AS i;
\else
INSERT INTO dim_cliente
    (cliente_id, cliente_hash, cod_municipio_dane, genero)
OVERRIDING SYSTEM VALUE
SELECT
    i,
    encode(sha256(convert_to('synthetic-' || i, 'UTF8')), 'hex'),
    '11001',
    CASE WHEN i % 2 = 0 THEN 'M' ELSE 'F' END
FROM generate_series(1, 125000) AS i;
\endif

\echo === GENERATING INVOICES ===

INSERT INTO fact_factura (
    factura_id, tienda_id, fecha_id, hora_id,
    canal_id, cliente_id, prefijo, numero,
    subtotal, descuento, iva, total,
    estado, updated_at, lote
)
OVERRIDING SYSTEM VALUE
SELECT
    i,
    (i - 1) % 150 + 1,
    to_char(d, 'YYYYMMDD')::integer,
    i % 1440,
    i % 4 + 1,
    i % 125000 + 1,
    'FV',
    i,
    amount,
    0,
    0,
    amount,
    CASE WHEN i % 100 = 0 THEN 'A' ELSE 'E' END,
    d::timestamp,
    CASE
        WHEN d < DATE '2026-07-01' THEN 'historical'
        WHEN d < DATE '2026-08-01' THEN '01'
        ELSE '02'
    END
FROM generate_series(1, 730000) AS i
CROSS JOIN LATERAL (
    SELECT DATE '2025-01-01' + ((i - 1) % 608) AS d,
           (CASE WHEN i <= 475000 THEN 4 ELSE 3 END)
           * (1000 + i % 90000) AS amount
) AS values_generated;

\echo === GENERATING SALES ===

INSERT INTO fact_ventas (
    factura_id, producto_id, linea, cantidad,
    precio_unitario, descuento_linea,
    iva_linea, total_linea
)
SELECT
    i,
    (i + line) % 3465 + 1,
    line,
    1,
    1000 + i % 90000,
    0,
    0,
    1000 + i % 90000
FROM generate_series(1, 730000) AS i
CROSS JOIN LATERAL generate_series(
    1, CASE WHEN i <= 475000 THEN 4 ELSE 3 END
) AS line;

\echo === GENERATING PAYMENTS ===

INSERT INTO fact_pagos (
    factura_id, medio_pago_id, secuencia,
    valor, franquicia, cuotas
)
SELECT
    factura_id,
    factura_id % 7 + 1,
    sequence,
    CASE
        WHEN factura_id > 30000 THEN total
        WHEN sequence = 1 THEN trunc(total / 2, 2)
        ELSE total - trunc(total / 2, 2)
    END,
    NULL,
    NULL
FROM fact_factura
CROSS JOIN LATERAL generate_series(
    1, CASE WHEN factura_id <= 30000 THEN 2 ELSE 1 END
) AS sequence
ORDER BY factura_id, sequence;

\echo === VALIDATING COUNTS AND TOTALS ===

DO $$
BEGIN
    IF (SELECT COUNT(*) FROM dim_cliente) <> 125000
       OR (SELECT COUNT(*) FROM fact_factura) <> 730000
       OR (SELECT COUNT(*) FROM fact_ventas) <> 2665000
       OR (SELECT COUNT(*) FROM fact_pagos) <> 760000
    THEN
        RAISE EXCEPTION 'Row count mismatch';
    END IF;

    IF EXISTS (
        WITH details AS (
            SELECT factura_id, SUM(total_linea) AS total
            FROM fact_ventas
            GROUP BY factura_id
        ),
        payments AS (
            SELECT factura_id, SUM(valor) AS total
            FROM fact_pagos
            GROUP BY factura_id
        )
        SELECT 1
        FROM fact_factura f
        FULL JOIN details d USING (factura_id)
        FULL JOIN payments p USING (factura_id)
        WHERE f.factura_id IS NULL
           OR d.total IS DISTINCT FROM f.total
           OR p.total IS DISTINCT FROM f.total
    ) THEN
        RAISE EXCEPTION 'Financial reconciliation failed';
    END IF;
END
$$;

COMMIT;

\echo === LOAD AND RECONCILIATION COMPLETED ===
