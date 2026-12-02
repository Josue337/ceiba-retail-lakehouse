BEGIN;

-- Internal analytical base.
-- Invoice status semantics must be approved before API exposure.

CREATE VIEW dw.vw_facturas_analiticas AS
SELECT
    f.factura_id,
    d.fecha,
    d.anio,
    d.mes,
    d.dia_semana,
    d.es_festivo,
    d.es_fin_semana,
    h.hora,
    h.franja_horaria,
    t.cod_tienda,
    t.nombre AS tienda,
    t.formato,
    t.municipio,
    t.departamento,
    t.region,
    t.zona,
    t.area_venta_m2,
    c.nombre AS canal,
    f.cliente_id,
    f.estado,
    f.subtotal,
    f.descuento,
    f.iva,
    f.total
FROM dw.fact_factura f
JOIN dw.dim_fecha d ON d.fecha_id = f.fecha_id
JOIN dw.dim_hora h ON h.hora_id = f.hora_id
JOIN dw.dim_tienda t ON t.tienda_id = f.tienda_id
JOIN dw.dim_canal c ON c.canal_id = f.canal_id;

-- 1. General indicators by invoice status.

CREATE VIEW dw.vw_resumen_ventas AS
SELECT
    estado,
    COUNT(*) AS cantidad_facturas,
    SUM(total) AS importe_facturado,
    SUM(descuento) AS total_descuentos,
    SUM(iva) AS total_iva,
    ROUND(AVG(total), 2) AS ticket_promedio,
    COUNT(DISTINCT cliente_id) AS clientes_identificados
FROM dw.vw_facturas_analiticas
GROUP BY estado;

-- 2. Daily sales trend.

CREATE VIEW dw.vw_tendencia_ventas AS
SELECT
    fecha,
    estado,
    COUNT(*) AS cantidad_facturas,
    SUM(total) AS importe_facturado
FROM dw.vw_facturas_analiticas
GROUP BY fecha, estado;

-- 3. Store performance.

CREATE VIEW dw.vw_ventas_tienda AS
SELECT
    cod_tienda,
    tienda,
    municipio,
    formato,
    estado,
    COUNT(*) AS cantidad_facturas,
    SUM(total) AS importe_facturado,
    ROUND(AVG(total), 2) AS ticket_promedio,
    ROUND(
        SUM(total) / NULLIF(area_venta_m2, 0),
        2
    ) AS importe_por_m2
FROM dw.vw_facturas_analiticas
GROUP BY
    cod_tienda,
    tienda,
    municipio,
    formato,
    estado,
    area_venta_m2;

-- 4. Geographical performance.

CREATE VIEW dw.vw_ventas_geografia AS
SELECT
    departamento,
    municipio,
    region,
    estado,
    COUNT(*) AS cantidad_facturas,
    SUM(total) AS importe_facturado
FROM dw.vw_facturas_analiticas
GROUP BY departamento, municipio, region, estado;

-- 5. Product performance.

CREATE VIEW dw.vw_ventas_producto AS
SELECT
    p.sku,
    p.descripcion,
    p.categoria,
    p.marca,
    p.es_marca_propia,
    f.estado,
    SUM(v.cantidad) AS unidades,
    SUM(v.total_linea) AS importe_lineas,
    COUNT(DISTINCT v.factura_id) AS cantidad_facturas
FROM dw.fact_ventas v
JOIN dw.dim_producto p
    ON p.producto_id = v.producto_id
JOIN dw.fact_factura f
    ON f.factura_id = v.factura_id
GROUP BY
    p.sku,
    p.descripcion,
    p.categoria,
    p.marca,
    p.es_marca_propia,
    f.estado;

-- 6. Sales channels.

CREATE VIEW dw.vw_ventas_canal AS
SELECT
    canal,
    estado,
    COUNT(*) AS cantidad_facturas,
    SUM(total) AS importe_facturado
FROM dw.vw_facturas_analiticas
GROUP BY canal, estado;

-- 7. Temporal analysis.

CREATE VIEW dw.vw_ventas_horario AS
SELECT
    hora,
    franja_horaria,
    dia_semana,
    es_festivo,
    es_fin_semana,
    estado,
    COUNT(*) AS cantidad_facturas,
    SUM(total) AS importe_facturado
FROM dw.vw_facturas_analiticas
GROUP BY
    hora,
    franja_horaria,
    dia_semana,
    es_festivo,
    es_fin_semana,
    estado;

-- 8. Payment methods.

CREATE VIEW dw.vw_medios_pago AS
SELECT
    m.cod_medio_pago,
    m.nombre AS medio_pago,
    m.tipo,
    f.estado,
    COUNT(*) AS cantidad_pagos,
    SUM(p.valor) AS importe_pagado
FROM dw.fact_pagos p
JOIN dw.dim_medio_pago m
    ON m.medio_pago_id = p.medio_pago_id
JOIN dw.fact_factura f
    ON f.factura_id = p.factura_id
GROUP BY
    m.cod_medio_pago,
    m.nombre,
    m.tipo,
    f.estado;

-- 9. Monthly target comparison.
-- Preserve months without invoices and distinguish
-- missing targets from targets equal to zero.

CREATE VIEW dw.vw_cumplimiento_metas AS
WITH facturacion AS (
    SELECT
        f.tienda_id,
        DATE_TRUNC('month', d.fecha)::DATE AS mes,
        f.estado,
        SUM(f.total) AS importe_facturado
    FROM dw.fact_factura f
    JOIN dw.dim_fecha d
        ON d.fecha_id = f.fecha_id
    GROUP BY
        f.tienda_id,
        DATE_TRUNC('month', d.fecha)::DATE,
        f.estado
)
SELECT
    t.cod_tienda,
    t.nombre AS tienda,
    m.mes,
    m.meta_venta,
    f.estado,
    COALESCE(f.importe_facturado, 0) AS importe_facturado,
    ROUND(
        100 * COALESCE(f.importe_facturado, 0)
        / NULLIF(m.meta_venta, 0),
        2
    ) AS porcentaje_por_estado
FROM dw.fact_metas m
JOIN dw.dim_tienda t
    ON t.tienda_id = m.tienda_id
LEFT JOIN facturacion f
    ON f.tienda_id = m.tienda_id
    AND f.mes = m.mes;

COMMIT;
