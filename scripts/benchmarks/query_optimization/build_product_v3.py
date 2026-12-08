from pathlib import Path

source = Path("/tmp/ceiba-d2343/product_candidate_v11.sql")
target = Path("/tmp/ceiba-d2343/product_candidate_v3.sql")

sql = source.read_text(encoding="utf-8")

start = sql.index("product_totals AS MATERIALIZED (")
end = sql.index("product_details AS MATERIALIZED (", start)

replacement = """
product_amounts AS (
    SELECT
        producto_id,
        SUM(cantidad) AS quantity,
        SUM(total_linea) AS sales
    FROM filtered
    GROUP BY producto_id
),
product_invoices AS (
    SELECT
        producto_id,
        COUNT(DISTINCT factura_id) AS invoice_count
    FROM filtered
    GROUP BY producto_id
),
product_totals AS MATERIALIZED (
    SELECT
        a.producto_id,
        a.quantity,
        a.sales,
        i.invoice_count
    FROM product_amounts a
    JOIN product_invoices i USING (producto_id)
),
"""

sql = sql[:start] + replacement + sql[end:]

target.write_text(sql, encoding="utf-8")

print(f"Candidate generated: {target}")
