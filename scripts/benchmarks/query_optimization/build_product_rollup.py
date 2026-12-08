"""Generate SQL for the disposable daily product rollup experiment."""

import argparse
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("output", type=Path)
destination = parser.parse_args().output
destination.mkdir(parents=True, exist_ok=True)

root = Path(__file__).resolve().parent
migration = (
    root.parents[2] / "sql/migrations/015_optimize_product_payment_analytics.sql"
).read_text(encoding="utf-8")
product, payment = migration.removeprefix("BEGIN;\n").rsplit(
    "CREATE OR REPLACE FUNCTION dw.payment_analytics(", 1
)
product = product.replace(
    "FUNCTION dw.product_analytics(",
    "FUNCTION benchmark_product_rollup.product_analytics(",
    1,
)
mapping_start = product.index("product_map AS MATERIALIZED")
mapping_end = product.index("        filtered AS MATERIALIZED")
mapping = product[mapping_start:mapping_end].rstrip().removesuffix(",")
begin = product.index("        filtered AS MATERIALIZED")
end = product.index("        product_details AS MATERIALIZED")
product = (
    product[:begin]
    + """        filtered_rollup AS NOT MATERIALIZED (
            SELECT r.*
            FROM benchmark_product_rollup.daily r
            WHERE (
                (p_start_date IS NULL AND p_end_date IS NULL)
                OR r.fecha_id IN (
                    SELECT d.fecha_id FROM dw.dim_fecha d
                    WHERE (p_start_date IS NULL OR d.fecha >= p_start_date)
                      AND (p_end_date IS NULL OR d.fecha <= p_end_date)
                )
            ) AND (
                (p_city IS NULL AND p_store IS NULL)
                OR r.tienda_id IN (
                    SELECT t.tienda_id FROM dw.dim_tienda t
                    WHERE (p_city IS NULL OR t.municipio = p_city)
                      AND (p_store IS NULL OR t.cod_tienda = p_store)
                )
            )
        ),
        product_totals AS MATERIALIZED (
            SELECT producto_id, SUM(quantity) AS quantity, SUM(sales) AS sales,
                SUM(invoice_count)::bigint AS invoice_count
            FROM filtered_rollup
            WHERE grain = 3
            GROUP BY producto_id
        ),
"""
    + product[end:]
)
product = product.replace(
    "SELECT COUNT(*)\n                    FROM invoice_groups",
    "SELECT COALESCE(SUM(invoice_count), 0)::bigint\n"
    "                    FROM filtered_rollup\n                    WHERE grain = 7",
)
begin = product.index("        -- Count both dimension memberships")
end = product.index("        categories AS (", begin)
product = (
    product[:begin]
    + """        category_invoices AS (
            SELECT category_id, SUM(invoice_count)::bigint AS invoice_count
            FROM filtered_rollup
            WHERE grain = 5
            GROUP BY category_id
        ),
        brand_invoices AS (
            SELECT brand_id, SUM(invoice_count)::bigint AS invoice_count
            FROM filtered_rollup
            WHERE grain = 6
            GROUP BY brand_id
        ),
"""
    + product[end:]
)
setup = (
    """BEGIN;
DO $$
BEGIN
    IF current_database() <> 'ceiba_dw_benchmark' THEN
        RAISE EXCEPTION 'Benchmark database required';
    END IF;
END
$$;
CREATE SCHEMA benchmark_product_rollup;
REVOKE ALL ON SCHEMA benchmark_product_rollup FROM PUBLIC;
GRANT USAGE ON SCHEMA benchmark_product_rollup TO ceiba_api;
CREATE MATERIALIZED VIEW benchmark_product_rollup.daily AS
WITH """
    + mapping
    + """
SELECT
    f.fecha_id, f.tienda_id, v.producto_id, p.category_id, p.brand_id,
    GROUPING(v.producto_id, p.category_id, p.brand_id) AS grain,
    CASE WHEN GROUPING(v.producto_id) = 0 THEN SUM(v.cantidad) END AS quantity,
    CASE WHEN GROUPING(v.producto_id) = 0 THEN SUM(v.total_linea) END AS sales,
    COUNT(DISTINCT f.factura_id) AS invoice_count
FROM dw.fact_ventas v
JOIN product_map p USING (producto_id)
JOIN dw.fact_factura f USING (factura_id)
JOIN dw.estados_venta_aprobados e USING (estado)
GROUP BY f.fecha_id, f.tienda_id,
    GROUPING SETS ((v.producto_id), (p.category_id), (p.brand_id), ());
CREATE INDEX ON benchmark_product_rollup.daily (grain, fecha_id, tienda_id);
ANALYZE benchmark_product_rollup.daily;
"""
)
payment = (
    "CREATE OR REPLACE FUNCTION benchmark_product_rollup.payment_analytics("
    + payment.removesuffix("COMMIT;\n")
)
acl = """REVOKE ALL ON FUNCTION
    benchmark_product_rollup.product_analytics(date,date,text,text) FROM PUBLIC;
REVOKE ALL ON FUNCTION
    benchmark_product_rollup.payment_analytics(date,date,text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION
    benchmark_product_rollup.product_analytics(date,date,text,text) TO ceiba_api;
GRANT EXECUTE ON FUNCTION
    benchmark_product_rollup.payment_analytics(date,date,text,text) TO ceiba_api;
COMMIT;
SELECT grain, count(*) FROM benchmark_product_rollup.daily
GROUP BY grain ORDER BY grain;
SELECT pg_total_relation_size('benchmark_product_rollup.daily');
"""
regression = (root / "regression.sql").read_text(encoding="utf-8")
regression = regression.replace(
    "dw.product_analytics", "benchmark_product_rollup.product_analytics"
)
regression = regression.replace(
    "DO $$\nBEGIN\n    IF EXISTS (",
    "REFRESH MATERIALIZED VIEW benchmark_product_rollup.daily;\n\n"
    "DO $$\nBEGIN\n    IF EXISTS (",
    1,
)
regression = regression.replace(
    "SET LOCAL ROLE ceiba_api;",
    """SET LOCAL ROLE ceiba_api;
DO $$
BEGIN
    BEGIN
        PERFORM 1 FROM benchmark_product_rollup.daily LIMIT 1;
        RAISE EXCEPTION 'ceiba_api can read the daily product rollup directly';
    EXCEPTION WHEN insufficient_privilege THEN
        NULL;
    END;
END
$$;""",
    1,
)
(destination / "rollup.sql").write_text(
    setup + product + payment + acl, encoding="utf-8"
)
(destination / "rollup-regression.sql").write_text(regression, encoding="utf-8")
