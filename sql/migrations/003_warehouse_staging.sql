BEGIN;

CREATE SCHEMA IF NOT EXISTS dw_staging;

REVOKE ALL ON SCHEMA dw_staging FROM PUBLIC;

-- Dimension staging tables without generated surrogate keys.

CREATE TABLE dw_staging.dim_fecha AS
SELECT * FROM dw.dim_fecha WITH NO DATA;

CREATE TABLE dw_staging.dim_hora AS
SELECT * FROM dw.dim_hora WITH NO DATA;

CREATE TABLE dw_staging.dim_tienda AS
SELECT
    cod_tienda,
    nombre,
    formato,
    cod_zona,
    zona,
    cod_municipio_dane,
    municipio,
    departamento,
    region,
    latitud,
    longitud,
    area_venta_m2,
    estado,
    fecha_apertura,
    fecha_cierre
FROM dw.dim_tienda WITH NO DATA;

CREATE TABLE dw_staging.dim_producto AS
SELECT
    sku,
    descripcion,
    cod_categoria,
    categoria,
    categoria_padre,
    cod_marca,
    marca,
    es_marca_propia,
    unidad_medida,
    es_granel,
    tarifa_iva,
    activo
FROM dw.dim_producto WITH NO DATA;

CREATE TABLE dw_staging.dim_cliente AS
SELECT
    cliente_hash,
    cod_municipio_dane,
    genero
FROM dw.dim_cliente WITH NO DATA;

CREATE TABLE dw_staging.dim_canal AS
SELECT
    cod_canal,
    nombre,
    es_digital
FROM dw.dim_canal WITH NO DATA;

CREATE TABLE dw_staging.dim_medio_pago AS
SELECT
    cod_medio_pago,
    nombre,
    tipo
FROM dw.dim_medio_pago WITH NO DATA;

CREATE TABLE dw_staging.dim_horario_tienda (
    cod_tienda TEXT NOT NULL,
    dia_semana SMALLINT NOT NULL,
    vigente_desde DATE NOT NULL,
    vigente_hasta DATE,
    hora_apertura TIME,
    hora_cierre TIME,
    es_24h BOOLEAN NOT NULL
);

-- Fact staging tables using natural business keys.

CREATE TABLE dw_staging.fact_factura (
    cod_tienda TEXT NOT NULL,
    prefijo TEXT NOT NULL,
    numero BIGINT NOT NULL,
    fecha_id INTEGER NOT NULL,
    hora_id SMALLINT NOT NULL,
    cod_canal TEXT NOT NULL,
    cliente_hash VARCHAR(64),
    subtotal NUMERIC(14,2) NOT NULL,
    descuento NUMERIC(14,2) NOT NULL,
    iva NUMERIC(14,2) NOT NULL,
    total NUMERIC(14,2) NOT NULL,
    estado VARCHAR(1) NOT NULL,
    updated_at TIMESTAMP NOT NULL,
    lote TEXT NOT NULL
);

CREATE TABLE dw_staging.fact_ventas (
    cod_tienda TEXT NOT NULL,
    prefijo TEXT NOT NULL,
    numero BIGINT NOT NULL,
    linea SMALLINT NOT NULL,
    sku TEXT NOT NULL,
    cantidad NUMERIC(10,3) NOT NULL,
    precio_unitario NUMERIC(12,2) NOT NULL,
    descuento_linea NUMERIC(12,2),
    iva_linea NUMERIC(12,2) NOT NULL,
    total_linea NUMERIC(14,2) NOT NULL
);

CREATE TABLE dw_staging.fact_pagos (
    cod_tienda TEXT NOT NULL,
    prefijo TEXT NOT NULL,
    numero BIGINT NOT NULL,
    secuencia SMALLINT NOT NULL,
    cod_medio_pago TEXT NOT NULL,
    valor NUMERIC(14,2) NOT NULL,
    franquicia TEXT,
    cuotas SMALLINT
);

CREATE TABLE dw_staging.fact_metas (
    cod_tienda TEXT NOT NULL,
    mes DATE NOT NULL,
    meta_venta NUMERIC(18,2)
);

-- Successful warehouse publication audit.

CREATE TABLE dw.etl_publicaciones (
    execution_id UUID PRIMARY KEY,
    source_fingerprint VARCHAR(64) NOT NULL UNIQUE,
    row_counts JSONB NOT NULL,
    published_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (source_fingerprint ~ '^[0-9a-f]{64}$')
);

COMMIT;
