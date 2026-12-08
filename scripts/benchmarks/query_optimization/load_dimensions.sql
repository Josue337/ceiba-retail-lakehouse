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
    IF current_schema() NOT IN ('dw',
        'bench_full_original',
        'bench_full_optimized'
    ) THEN
        RAISE EXCEPTION 'Invalid target schema';
    END IF;
END
$$;

INSERT INTO dim_canal (
    canal_id, cod_canal, nombre, es_digital
)
OVERRIDING SYSTEM VALUE
SELECT
    i,
    'CAN' || i,
    'Synthetic channel ' || i,
    i % 2 = 0
FROM generate_series(1, 4) AS g(i);

INSERT INTO dim_medio_pago (
    medio_pago_id, cod_medio_pago, nombre, tipo
)
OVERRIDING SYSTEM VALUE
SELECT
    i,
    'MP' || i,
    'Synthetic payment ' || i,
    'SYNTHETIC'
FROM generate_series(1, 7) AS g(i);

INSERT INTO dim_tienda (
    tienda_id, cod_tienda, nombre, formato,
    cod_zona, zona, cod_municipio_dane,
    municipio, departamento, region,
    latitud, longitud, area_venta_m2,
    estado, fecha_apertura, fecha_cierre
)
OVERRIDING SYSTEM VALUE
SELECT
    i,
    'TEST' || lpad(i::text, 3, '0'),
    'Synthetic store ' || i,
    'SUPERMERCADO',
    'Z' || (i % 8 + 1),
    'Synthetic zone ' || (i % 8 + 1),
    '11001',
    'Bogota',
    'Bogota',
    'CENTRO',
    4.609710,
    -74.081750,
    1000.00,
    'A',
    DATE '2020-01-01',
    NULL
FROM generate_series(1, 150) AS g(i);

INSERT INTO dim_producto (
    producto_id, sku, descripcion,
    cod_categoria, categoria, categoria_padre,
    cod_marca, marca, es_marca_propia,
    unidad_medida, es_granel, tarifa_iva, activo
)
OVERRIDING SYSTEM VALUE
SELECT
    i,
    'SKU' || lpad(i::text, 5, '0'),
    'Synthetic product ' || i,
    'CAT' || (i % 58 + 1),
    'Category ' || (i % 58 + 1),
    'Synthetic parent category',
    'MAR' || (i % 400 + 1),
    'Brand ' || (i % 400 + 1),
    i % 5 = 0,
    'UND',
    false,
    0.00,
    true
FROM generate_series(1, 3465) AS g(i);

INSERT INTO dim_fecha (
    fecha_id, fecha, anio, mes,
    trimestre, dia, dia_semana,
    es_fin_semana, es_festivo, nombre_festivo
)
SELECT
    to_char(d, 'YYYYMMDD')::integer,
    d::date,
    extract(year FROM d)::smallint,
    extract(month FROM d)::smallint,
    extract(quarter FROM d)::smallint,
    extract(day FROM d)::smallint,
    extract(isodow FROM d)::smallint,
    extract(isodow FROM d) IN (6, 7),
    false,
    NULL
FROM generate_series(
    DATE '2025-01-01',
    DATE '2026-12-31',
    INTERVAL '1 day'
) AS g(d);

INSERT INTO dim_hora (
    hora_id, hora, minuto, franja_horaria
)
SELECT
    i,
    i / 60,
    i % 60,
    CASE
        WHEN i < 360 THEN 'MADRUGADA'
        WHEN i < 720 THEN 'MANANA'
        WHEN i < 1080 THEN 'TARDE'
        ELSE 'NOCHE'
    END
FROM generate_series(0, 1439) AS g(i);

INSERT INTO dim_horario_tienda (
    horario_id, tienda_id, dia_semana,
    vigente_desde, vigente_hasta,
    hora_apertura, hora_cierre, es_24h
)
OVERRIDING SYSTEM VALUE
SELECT
    i,
    (i - 1) % 150 + 1,
    ((i - 1) / 150) % 7 + 1,
    DATE '2025-01-01' +
        (((i - 1) / 1050) * 365),
    NULL,
    TIME '08:00',
    TIME '21:00',
    false
FROM generate_series(1, 1246) AS g(i);

INSERT INTO fact_metas (
    meta_id, tienda_id, mes, meta_venta
)
OVERRIDING SYSTEM VALUE
SELECT
    i,
    (i - 1) % 150 + 1,
    (
        DATE '2025-01-01' +
        ((i - 1) / 150) * INTERVAL '1 month'
    )::date,
    100000000.00 + i * 1000
FROM generate_series(1, 3600) AS g(i);

COMMIT;
