BEGIN;

CREATE SCHEMA IF NOT EXISTS dw;

-- DIMENSIONS

CREATE TABLE dw.dim_fecha (
    fecha_id INTEGER PRIMARY KEY,
    fecha DATE NOT NULL UNIQUE,
    anio SMALLINT NOT NULL,
    mes SMALLINT NOT NULL CHECK (mes BETWEEN 1 AND 12),
    trimestre SMALLINT NOT NULL CHECK (trimestre BETWEEN 1 AND 4),
    dia SMALLINT NOT NULL CHECK (dia BETWEEN 1 AND 31),
    dia_semana SMALLINT NOT NULL CHECK (dia_semana BETWEEN 1 AND 7),
    es_fin_semana BOOLEAN NOT NULL,
    es_festivo BOOLEAN NOT NULL,
    nombre_festivo TEXT
);

CREATE TABLE dw.dim_hora (
    hora_id SMALLINT PRIMARY KEY,
    hora SMALLINT NOT NULL CHECK (hora BETWEEN 0 AND 23),
    minuto SMALLINT NOT NULL CHECK (minuto BETWEEN 0 AND 59),
    franja_horaria TEXT NOT NULL,
    UNIQUE (hora, minuto)
);

CREATE TABLE dw.dim_tienda (
    tienda_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    cod_tienda TEXT NOT NULL UNIQUE,
    nombre TEXT NOT NULL,
    formato TEXT NOT NULL,
    cod_zona TEXT NOT NULL,
    zona TEXT,
    cod_municipio_dane VARCHAR(5) NOT NULL,
    municipio TEXT,
    departamento TEXT,
    region TEXT,
    latitud NUMERIC(9,6),
    longitud NUMERIC(9,6),
    area_venta_m2 NUMERIC(8,2),
    estado TEXT NOT NULL,
    fecha_apertura DATE NOT NULL,
    fecha_cierre DATE
);

CREATE TABLE dw.dim_producto (
    producto_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    sku TEXT NOT NULL UNIQUE,
    descripcion TEXT NOT NULL,
    cod_categoria TEXT NOT NULL,
    categoria TEXT,
    categoria_padre TEXT,
    cod_marca TEXT,
    marca TEXT,
    es_marca_propia BOOLEAN,
    unidad_medida TEXT NOT NULL,
    es_granel BOOLEAN NOT NULL,
    tarifa_iva NUMERIC(4,2) NOT NULL,
    activo BOOLEAN NOT NULL
);

CREATE TABLE dw.dim_cliente (
    cliente_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    cliente_hash VARCHAR(64) NOT NULL UNIQUE,
    cod_municipio_dane VARCHAR(5),
    genero TEXT
);

CREATE TABLE dw.dim_canal (
    canal_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    cod_canal TEXT NOT NULL UNIQUE,
    nombre TEXT NOT NULL,
    es_digital BOOLEAN NOT NULL
);

CREATE TABLE dw.dim_medio_pago (
    medio_pago_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    cod_medio_pago TEXT NOT NULL UNIQUE,
    nombre TEXT NOT NULL,
    tipo TEXT NOT NULL
);

CREATE TABLE dw.dim_horario_tienda (
    horario_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tienda_id BIGINT NOT NULL REFERENCES dw.dim_tienda(tienda_id),
    dia_semana SMALLINT NOT NULL CHECK (dia_semana BETWEEN 1 AND 7),
    vigente_desde DATE NOT NULL,
    vigente_hasta DATE,
    hora_apertura TIME,
    hora_cierre TIME,
    es_24h BOOLEAN NOT NULL,
    UNIQUE (tienda_id, dia_semana, vigente_desde),
    CHECK (
        vigente_hasta IS NULL
        OR vigente_hasta >= vigente_desde
    )
);

-- FACT TABLES

CREATE TABLE dw.fact_factura (
    factura_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tienda_id BIGINT NOT NULL REFERENCES dw.dim_tienda(tienda_id),
    fecha_id INTEGER NOT NULL REFERENCES dw.dim_fecha(fecha_id),
    hora_id SMALLINT NOT NULL REFERENCES dw.dim_hora(hora_id),
    canal_id BIGINT NOT NULL REFERENCES dw.dim_canal(canal_id),
    cliente_id BIGINT REFERENCES dw.dim_cliente(cliente_id),
    prefijo TEXT NOT NULL,
    numero BIGINT NOT NULL,
    subtotal NUMERIC(14,2) NOT NULL,
    descuento NUMERIC(14,2) NOT NULL,
    iva NUMERIC(14,2) NOT NULL,
    total NUMERIC(14,2) NOT NULL,
    estado VARCHAR(1) NOT NULL,
    updated_at TIMESTAMP NOT NULL,
    lote TEXT NOT NULL CHECK (lote IN ('historical', '01', '02')),
    UNIQUE (tienda_id, prefijo, numero)
);

CREATE TABLE dw.fact_ventas (
    venta_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    factura_id BIGINT NOT NULL REFERENCES dw.fact_factura(factura_id),
    producto_id BIGINT NOT NULL REFERENCES dw.dim_producto(producto_id),
    linea SMALLINT NOT NULL,
    cantidad NUMERIC(10,3) NOT NULL,
    precio_unitario NUMERIC(12,2) NOT NULL,
    descuento_linea NUMERIC(12,2),
    iva_linea NUMERIC(12,2) NOT NULL,
    total_linea NUMERIC(14,2) NOT NULL,
    UNIQUE (factura_id, linea)
);

CREATE TABLE dw.fact_pagos (
    pago_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    factura_id BIGINT NOT NULL REFERENCES dw.fact_factura(factura_id),
    medio_pago_id BIGINT NOT NULL
        REFERENCES dw.dim_medio_pago(medio_pago_id),
    secuencia SMALLINT NOT NULL,
    valor NUMERIC(14,2) NOT NULL,
    franquicia TEXT,
    cuotas SMALLINT,
    UNIQUE (factura_id, secuencia)
);

CREATE TABLE dw.fact_metas (
    meta_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tienda_id BIGINT NOT NULL REFERENCES dw.dim_tienda(tienda_id),
    mes DATE NOT NULL CHECK (EXTRACT(DAY FROM mes) = 1),
    meta_venta NUMERIC(18,2),
    UNIQUE (tienda_id, mes)
);

-- QUERY INDEXES

CREATE INDEX idx_factura_fecha
    ON dw.fact_factura(fecha_id);

CREATE INDEX idx_factura_tienda_fecha
    ON dw.fact_factura(tienda_id, fecha_id);

CREATE INDEX idx_factura_canal
    ON dw.fact_factura(canal_id);

CREATE INDEX idx_factura_cliente
    ON dw.fact_factura(cliente_id);

CREATE INDEX idx_ventas_producto
    ON dw.fact_ventas(producto_id);

CREATE INDEX idx_pagos_medio
    ON dw.fact_pagos(medio_pago_id);

CREATE INDEX idx_metas_mes
    ON dw.fact_metas(mes);

COMMIT;
