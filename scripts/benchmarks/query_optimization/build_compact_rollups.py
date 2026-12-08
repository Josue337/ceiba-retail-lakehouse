"""Generate disposable exact hybrids from the existing rollup SQL templates."""

import argparse
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("output", type=Path)
args = parser.parse_args()
source = (args.output / "rollup.sql").read_text(encoding="utf-8")
regression = (args.output / "rollup-regression.sql").read_text(encoding="utf-8")

# All candidates rebuild from facts using the same four exact grouping sets.
for name in ("global", "date", "date-int", "month"):
    period = name.split("-")[0]
    schema = f"benchmark_product_{name.replace('-', '_')}"
    candidate = source.replace("benchmark_product_rollup", schema)
    period_column = {
        "global": "",
        "date": "f.fecha_id",
        "month": "date_trunc('month', d.fecha)::date",
    }[period]
    projection = (
        period_column + " AS month, "
        if period == "month"
        else (period_column + ", " if period_column else "")
    )
    candidate = candidate.replace(
        "f.fecha_id, f.tienda_id, v.producto_id",
        projection + "v.producto_id",
    )
    candidate = candidate.replace(
        "GROUP BY f.fecha_id, f.tienda_id,\n    GROUPING SETS",
        "GROUP BY "
        + (period_column + ",\n    " if period_column else "")
        + "GROUPING SETS",
    )
    candidate = candidate.replace(
        f"CREATE INDEX ON {schema}.daily (grain, fecha_id, tienda_id);\n", ""
    )
    if period == "date":
        start = candidate.index("SELECT\n    f.fecha_id, v.producto_id")
        end = candidate.index("\nFROM dw.fact_ventas v", start)
        # Wide columns first avoid padding; the four grain codes fit in smallint.
        candidate = (
            candidate[:start]
            + """SELECT
    COUNT(DISTINCT f.factura_id) AS invoice_count,
    v.producto_id, f.fecha_id, p.category_id, p.brand_id,
    GROUPING(v.producto_id, p.category_id, p.brand_id)::smallint AS grain,
    CASE WHEN GROUPING(v.producto_id) = 0 THEN SUM(v.cantidad) END AS quantity,
    CASE WHEN GROUPING(v.producto_id) = 0 THEN SUM(v.total_linea) END AS sales
""".rstrip()
            + candidate[end:]
        )
    if name == "date-int":
        # Explicit narrowing raises if a future dimension or daily count overflows.
        candidate = candidate.replace(
            "COUNT(DISTINCT f.factura_id) AS invoice_count,",
            "COUNT(DISTINCT f.factura_id)::integer AS invoice_count,",
            1,
        ).replace(
            "v.producto_id, f.fecha_id, p.category_id, p.brand_id,",
            "v.producto_id::integer AS producto_id, "
            "f.fecha_id, p.category_id, p.brand_id,",
            1,
        )
    fallback = "p_city IS NOT NULL OR p_store IS NOT NULL"
    if period == "global":
        fallback += "\n       OR p_start_date IS NOT NULL OR p_end_date IS NOT NULL"
    elif period == "month":
        candidate = candidate.replace(
            "JOIN dw.fact_factura f USING (factura_id)",
            "JOIN dw.fact_factura f USING (factura_id)\n"
            "JOIN dw.dim_fecha d USING (fecha_id)",
            1,
        )
        fallback += """
       OR (p_start_date IS NOT NULL AND EXTRACT(DAY FROM p_start_date) <> 1)
       OR (p_end_date IS NOT NULL AND EXTRACT(DAY FROM p_end_date + 1) <> 1)"""
    candidate = candidate.replace(
        "    RETURN (\n",
        f"""    IF {fallback} THEN
        RETURN dw.product_analytics(p_start_date, p_end_date, p_city, p_store);
    END IF;

    RETURN (
""",
        1,
    )
    start = candidate.index(
        "            WHERE (", candidate.index("filtered_rollup AS")
    )
    end = candidate.index("\n        ),", start)
    filter_sql = {
        "global": "",
        "date": candidate[start:end].split(") AND (", 1)[0].rstrip()
        + "\n            )",
        "month": """            WHERE (p_start_date IS NULL OR r.month >= p_start_date)
              AND (p_end_date IS NULL OR r.month <= p_end_date)""",
    }[period]
    candidate = candidate[:start] + filter_sql + candidate[end:]
    candidate = candidate.replace(
        "COMMIT;",
        f"""DO $$
BEGIN
    IF pg_total_relation_size('{schema}.daily') > 104857600 THEN
        RAISE EXCEPTION 'Compact candidate exceeds 100 MiB: % bytes',
            pg_total_relation_size('{schema}.daily');
    END IF;
END
$$;
COMMIT;""",
    )
    (args.output / f"compact-{name}.sql").write_text(candidate, encoding="utf-8")
    test = regression.replace("benchmark_product_rollup", schema)
    test = test.replace(
        "('start',",
        "('dates broad', '2025-02-01', '2026-07-15', NULL, NULL),\n"
        "            ('full months', '2025-04-01', '2026-05-31', NULL, NULL),\n"
        "            ('start',",
    )
    (args.output / f"compact-{name}-regression.sql").write_text(test, encoding="utf-8")
