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

INSERT INTO dw.etl_publicaciones (
    execution_id,
    source_fingerprint,
    row_counts
)
VALUES (
    '00000000-0000-4000-8000-000000000001',
    encode(
        sha256(convert_to('d2343-synthetic-v1', 'UTF8')),
        'hex'
    ),
    jsonb_build_object(
        'dim_fecha', (SELECT COUNT(*) FROM dw.dim_fecha),
        'dim_hora', (SELECT COUNT(*) FROM dw.dim_hora),
        'dim_tienda', (SELECT COUNT(*) FROM dw.dim_tienda),
        'dim_producto', (SELECT COUNT(*) FROM dw.dim_producto),
        'dim_cliente', (SELECT COUNT(*) FROM dw.dim_cliente),
        'dim_canal', (SELECT COUNT(*) FROM dw.dim_canal),
        'dim_medio_pago', (SELECT COUNT(*) FROM dw.dim_medio_pago),
        'dim_horario_tienda', (SELECT COUNT(*) FROM dw.dim_horario_tienda),
        'fact_factura', (SELECT COUNT(*) FROM dw.fact_factura),
        'fact_ventas', (SELECT COUNT(*) FROM dw.fact_ventas),
        'fact_pagos', (SELECT COUNT(*) FROM dw.fact_pagos),
        'fact_metas', (SELECT COUNT(*) FROM dw.fact_metas)
    )
);

COMMIT;
