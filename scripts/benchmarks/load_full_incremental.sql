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

CREATE TEMP TABLE incoming_invoices
ON COMMIT DROP AS
SELECT
    i AS numero,
    (i - 1) % 150 + 1 AS tienda_id,
    20260831 AS fecha_id,
    i % 1440 AS hora_id,
    i % 4 + 1 AS canal_id,
    sha256(
        convert_to(
            'synthetic-' ||
            (125001 + (i - 730001) % 2600),
            'UTF8'
        )
    ) AS cliente_hash,
    CASE
        WHEN i <= 760000 THEN 4
        ELSE 3
    END AS line_count,
    (1000 + i % 90000)::numeric(12,2)
        AS unit_price,
    TIMESTAMP '2026-08-31 12:00:00'
        AS updated_at
FROM generate_series(730001, 770000) AS g(i);

CREATE UNIQUE INDEX ON incoming_invoices (numero);

\echo === INSERTING NEW CUSTOMERS ===

INSERT INTO dim_cliente (
    cliente_hash,
    cod_municipio_dane,
    genero
)
SELECT
    sha256(convert_to('synthetic-' || i, 'UTF8')),
    '11001',
    CASE WHEN i % 2 = 0 THEN 'M' ELSE 'F' END
FROM generate_series(125001, 127600) AS g(i)
ON CONFLICT (cliente_hash) DO NOTHING;

\echo === INSERTING NEW INVOICES ===

CREATE TEMP TABLE inserted_invoices
ON COMMIT DROP AS
WITH inserted AS (
    INSERT INTO fact_factura (
        tienda_id, fecha_id, hora_id,
        canal_id, cliente_id, prefijo, numero,
        subtotal, descuento, iva, total,
        estado, updated_at, lote
    )
    SELECT
        s.tienda_id,
        s.fecha_id,
        s.hora_id,
        s.canal_id,
        c.cliente_id,
        'FV',
        s.numero,
        s.line_count * s.unit_price,
        0,
        0,
        s.line_count * s.unit_price,
        'E',
        s.updated_at,
        '02'
    FROM incoming_invoices s
    JOIN dim_cliente c
        ON c.cliente_hash = s.cliente_hash
    ORDER BY s.numero
    ON CONFLICT (tienda_id, prefijo, numero)
        DO NOTHING
    RETURNING factura_id, numero, total
)
SELECT * FROM inserted;

SELECT count(*) AS inserted_invoice_count
FROM inserted_invoices;

\echo === INSERTING NEW DETAILS ===

INSERT INTO fact_ventas (
    factura_id, producto_id, linea,
    cantidad, precio_unitario,
    descuento_linea, iva_linea, total_linea
)
SELECT
    f.factura_id,
    (s.numero + line) % 3465 + 1,
    line,
    1,
    s.unit_price,
    0,
    0,
    s.unit_price
FROM inserted_invoices f
JOIN incoming_invoices s USING (numero)
CROSS JOIN LATERAL
    generate_series(1, s.line_count) AS g(line);

\echo === INSERTING NEW PAYMENTS ===

INSERT INTO fact_pagos (
    factura_id, medio_pago_id,
    secuencia, valor, franquicia, cuotas
)
SELECT
    f.factura_id,
    f.numero % 7 + 1,
    seq,
    CASE
        WHEN f.numero > 732000 THEN f.total
        WHEN seq = 1 THEN trunc(f.total / 2, 2)
        ELSE f.total - trunc(f.total / 2, 2)
    END,
    NULL,
    NULL
FROM inserted_invoices f
CROSS JOIN LATERAL generate_series(
    1,
    CASE WHEN f.numero <= 732000 THEN 2 ELSE 1 END
) AS g(seq);

\echo === UPDATING EXISTING INVOICES ===

UPDATE fact_factura
SET estado = 'A',
    updated_at = TIMESTAMP '2026-08-31 13:00:00'
WHERE factura_id BETWEEN 1 AND 101
  AND estado = 'E'
  AND updated_at < TIMESTAMP '2026-08-31 13:00:00';

\echo === VALIDATING FINAL COUNTS ===

DO $$
BEGIN
    IF (SELECT count(*) FROM dim_cliente) <> 127600
       OR (SELECT count(*) FROM fact_factura) <> 770000
       OR (SELECT count(*) FROM fact_ventas) <> 2815000
       OR (SELECT count(*) FROM fact_pagos) <> 802000
    THEN
        RAISE EXCEPTION 'Incremental count mismatch';
    END IF;

    IF (
        SELECT count(*)
        FROM fact_factura
        WHERE factura_id BETWEEN 1 AND 101
          AND estado = 'A'
    ) <> 101 THEN
        RAISE EXCEPTION 'Invoice update mismatch';
    END IF;

    IF EXISTS (
        WITH details AS (
            SELECT factura_id, sum(total_linea) AS total
            FROM fact_ventas
            GROUP BY factura_id
        ),
        payments AS (
            SELECT factura_id, sum(valor) AS total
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

    RAISE NOTICE 'Incremental validation passed';
END
$$;

COMMIT;

\echo === INCREMENTAL TRANSACTION COMMITTED ===
