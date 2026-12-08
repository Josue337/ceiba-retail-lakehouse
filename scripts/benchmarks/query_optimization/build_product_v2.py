from pathlib import Path

source = Path("/tmp/ceiba-d2343/product_candidate_v11.sql")
target = Path("/tmp/ceiba-d2343/product_candidate_v2.sql")

sql = source.read_text(encoding="utf-8")

start = sql.index("product_totals AS MATERIALIZED (")

end = sql.index(
    "product_details AS MATERIALIZED (",
    start,
)

replacement = """
invoice_groups AS MATERIALIZED (
    SELECT
        factura_id,
        producto_id,
        category_id,
        brand_id,
        GROUPING(
            producto_id,
            category_id,
            brand_id
        ) AS group_type,
        SUM(cantidad) AS quantity,
        SUM(total_linea) AS sales
    FROM filtered
    GROUP BY GROUPING SETS (
        (factura_id),
        (factura_id, producto_id),
        (factura_id, category_id),
        (factura_id, brand_id)
    )
),
product_totals AS MATERIALIZED (
    SELECT
        producto_id,
        SUM(quantity) AS quantity,
        SUM(sales) AS sales,
        COUNT(*) AS invoice_count
    FROM invoice_groups
    WHERE group_type = 3
    GROUP BY producto_id
),
"""

sql = sql[:start] + replacement + sql[end:]

old = """SELECT COUNT(DISTINCT factura_id)
            FROM filtered"""

new = """SELECT COUNT(*)
            FROM invoice_groups
            WHERE group_type = 7"""

assert sql.count(old) == 1
sql = sql.replace(old, new, 1)

for field, group_type in (
    ("category_id", 5),
    ("brand_id", 6),
):
    old = f"""SELECT
        {field},
        COUNT(DISTINCT factura_id) AS invoice_count
    FROM filtered
    GROUP BY {field}"""

    new = f"""SELECT
        {field},
        COUNT(*) AS invoice_count
    FROM invoice_groups
    WHERE group_type = {group_type}
    GROUP BY {field}"""

    assert sql.count(old) == 1, field
    sql = sql.replace(old, new, 1)

assert "COUNT(DISTINCT" not in sql

target.write_text(sql, encoding="utf-8")

print(f"Candidate generated: {target}")
