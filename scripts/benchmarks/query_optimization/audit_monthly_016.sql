\set ON_ERROR_STOP on
BEGIN READ ONLY;
SELECT relname,
    pg_relation_size(oid) AS heap_bytes,
    pg_relation_size(oid, 'fsm') AS fsm_bytes,
    pg_relation_size(oid, 'vm') AS vm_bytes,
    CASE WHEN reltoastrelid <> 0 THEN pg_total_relation_size(reltoastrelid) ELSE 0 END
        AS toast_including_index_bytes,
    pg_table_size(oid) AS table_bytes,
    pg_indexes_size(oid) AS indexes_bytes,
    pg_total_relation_size(oid) AS total_bytes
FROM pg_class WHERE relnamespace = 'dw_product_monthly'::regnamespace AND relkind = 'r'
ORDER BY relname;
SELECT i.indexrelid::regclass, pg_total_relation_size(i.indexrelid) AS total_bytes
FROM pg_index i JOIN pg_class t ON t.oid = i.indrelid
WHERE t.relnamespace = 'dw_product_monthly'::regnamespace ORDER BY 1;
SELECT generation, aggregate_rows FROM dw_product_monthly.current;
SELECT count(*) AS months, sum(n) AS rows, avg(n) AS avg_rows_month, max(n) AS max_rows_month
FROM (SELECT month, count(*) AS n FROM dw_product_monthly.monthly GROUP BY month) p;

DO $$
BEGIN
    IF EXISTS (
        WITH facts AS (
            SELECT d.fecha - (extract(day FROM d.fecha)::int - 1) AS month,
                count(DISTINCT f.factura_id) AS invoices,
                sum(v.cantidad) AS quantity, sum(v.total_linea) AS sales
            FROM dw.fact_ventas v JOIN dw.fact_factura f USING (factura_id)
            JOIN dw.dim_fecha d USING (fecha_id)
            JOIN dw.dim_producto p USING (producto_id)
            JOIN dw.dim_tienda t ON t.tienda_id = f.tienda_id
            JOIN dw.estados_venta_aprobados e ON e.estado = f.estado
            GROUP BY 1
        ), stored AS (
            SELECT month, max(invoice_count) FILTER (WHERE grain = 7) AS invoices,
                sum(quantity) AS quantity, sum(sales) AS sales
            FROM dw_product_monthly.monthly
            GROUP BY month
        )
        SELECT FROM facts FULL JOIN stored USING (month)
        WHERE (facts.invoices, facts.quantity, facts.sales)
            IS DISTINCT FROM (stored.invoices, stored.quantity, stored.sales)
    ) THEN
        RAISE EXCEPTION 'Monthly totals differ from exact facts';
    END IF;
    RAISE NOTICE 'Monthly totals reconciled against all approved fact lines';
END
$$;
COMMIT;
