BEGIN;

-- Roles are provisioned separately by the database administrator.
REVOKE ALL ON SCHEMA dw, dw_staging FROM PUBLIC, ceiba_api, ceiba_etl;
REVOKE ALL ON ALL TABLES IN SCHEMA dw, dw_staging FROM PUBLIC, ceiba_api, ceiba_etl;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA dw, dw_staging FROM PUBLIC, ceiba_api, ceiba_etl;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA dw FROM PUBLIC, ceiba_api, ceiba_etl;

GRANT USAGE ON SCHEMA dw TO ceiba_api, ceiba_etl;
GRANT USAGE ON SCHEMA dw_staging TO ceiba_etl;
GRANT EXECUTE ON FUNCTION
    dw.sales_summary(date, date, text, text),
    dw.sales_temporal(date, date, text, text),
    dw.sales_geography(date, date, text, text),
    dw.customer_analytics(date, date, text, text),
    dw.product_analytics(date, date, text, text),
    dw.payment_analytics(date, date, text, text),
    dw.target_analytics(date, date, text, text),
    dw.dashboard_filters(),
    dw.lakehouse_status()
TO ceiba_api;
GRANT SELECT ON ALL TABLES IN SCHEMA dw_staging TO ceiba_etl;
GRANT SELECT, INSERT, UPDATE ON
    dw.dim_fecha, dw.dim_hora, dw.dim_tienda, dw.dim_producto, dw.dim_cliente,
    dw.dim_canal, dw.dim_medio_pago, dw.dim_horario_tienda,
    dw.fact_factura, dw.fact_ventas, dw.fact_pagos, dw.fact_metas,
    dw.etl_gold_current
TO ceiba_etl;
GRANT SELECT, INSERT ON dw.etl_publicaciones TO ceiba_etl;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA dw TO ceiba_etl;

DO $$
BEGIN
    EXECUTE format('GRANT TEMPORARY ON DATABASE %I TO ceiba_etl', current_database());
END
$$;

COMMIT;
