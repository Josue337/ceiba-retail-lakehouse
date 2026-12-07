"""Transactional, natural-key Gold loading with bounded temporary staging."""

from psycopg import sql

from pipelines.gold.loader import TABLE_COLUMNS, copy_dataframe
from pipelines.gold.warehouse import (
    DIRECT_DIMENSIONS,
    RELATIONAL_INSERTS,
    validate_warehouse_counts,
)

WAREHOUSE_MODEL_VERSION = "optimized-v1"

KEYS = {
    "dim_fecha": ("fecha_id",),
    "dim_hora": ("hora_id",),
    "dim_tienda": ("cod_tienda",),
    "dim_producto": ("sku",),
    "dim_cliente": ("cliente_hash",),
    "dim_canal": ("cod_canal",),
    "dim_medio_pago": ("cod_medio_pago",),
    "dim_horario_tienda": ("tienda_id", "dia_semana", "vigente_desde"),
    "fact_factura": ("tienda_id", "prefijo", "numero"),
    "fact_ventas": ("factura_id", "linea"),
    "fact_pagos": ("factura_id", "secuencia"),
    "fact_metas": ("tienda_id", "mes"),
}

TOTAL_COLUMNS = {
    "fact_factura": ("subtotal", "descuento", "iva", "total"),
    "fact_ventas": (
        "cantidad",
        "precio_unitario",
        "descuento_linea",
        "iva_linea",
        "total_linea",
    ),
    "fact_pagos": ("valor",),
    "fact_metas": ("meta_venta",),
}

REQUIRED_NONEMPTY = {
    "dim_tienda",
    "dim_producto",
    "fact_factura",
    "fact_ventas",
    "fact_pagos",
}
SCRATCH = sql.Identifier("pg_temp", "ceiba_gold_input")


def identifiers(names):
    return sql.SQL(", ").join(map(sql.Identifier, names))


def projected_rows(table):
    if table in DIRECT_DIMENSIONS:
        columns = TABLE_COLUMNS[table]
        expressions = [
            sql.SQL("decode(cliente_hash, 'hex')")
            if column == "cliente_hash"
            else sql.Identifier(column)
            for column in columns
        ]
        return columns, sql.SQL("SELECT {} FROM {}").format(
            sql.SQL(", ").join(expressions),
            SCRATCH,
        )

    insert, select = RELATIONAL_INSERTS[table].strip().split("SELECT", 1)
    columns = tuple(
        part.strip() for part in insert.split("(", 1)[1].split(")", 1)[0].split(",")
    )
    select = select.replace(f"dw_staging.{table}", "pg_temp.ceiba_gold_input")
    select = select.replace(
        "cl.cliente_hash = s.cliente_hash",
        "cl.cliente_hash = decode(s.cliente_hash, 'hex')",
    )
    return columns, sql.SQL("SELECT " + select)


def reconcile_table(cursor, table, target, source):
    if table not in TOTAL_COLUMNS:
        return
    aggregates = sql.SQL(", ").join(
        sql.SQL("{}({})").format(sql.SQL(function), sql.Identifier(column))
        for column in TOTAL_COLUMNS[table]
        for function in ("sum", "count")
    )
    cursor.execute(sql.SQL("SELECT {} FROM {}").format(aggregates, source))
    expected = cursor.fetchone()
    cursor.execute(sql.SQL("SELECT {} FROM {}").format(aggregates, target))
    if cursor.fetchone() != expected:
        raise ValueError(f"Warehouse total mismatch: {table}")


def stage_table(cursor, table, frame):
    template = sql.Identifier("dw_staging", table)
    cursor.execute(
        sql.SQL("CREATE TEMP TABLE ceiba_gold_input (LIKE {}) ON COMMIT DROP").format(
            template
        )
    )
    if table == "dim_cliente":
        # Migration 003 inherits the optimized target type for this dimension.
        cursor.execute(
            sql.SQL(
                "ALTER TABLE {} ALTER COLUMN cliente_hash TYPE text "
                "USING cliente_hash::text"
            ).format(SCRATCH)
        )
    rows = copy_dataframe(cursor, table, frame, target=SCRATCH)
    if table in REQUIRED_NONEMPTY and rows == 0:
        raise ValueError(f"Unexpected empty Gold table: {table}")

    columns, projection = projected_rows(table)
    keys = KEYS[table]
    cte = sql.SQL("WITH incoming ({}) AS ({}) ").format(
        identifiers(columns), projection
    )
    cursor.execute(
        cte
        + sql.SQL(
            "SELECT COUNT(*), COUNT(DISTINCT ROW({})) FROM incoming WHERE {}"
        ).format(
            identifiers(keys),
            sql.SQL(" AND ").join(
                sql.SQL("{} IS NOT NULL").format(sql.Identifier(key)) for key in keys
            ),
        )
    )
    if cursor.fetchone() != (rows, rows):
        raise ValueError(f"Missing reference or duplicate business key: {table}")

    return rows, columns, cte


def verify_rows(cursor, table, target, columns, cte):
    # Compare the complete payload after resolving dimensions against this DW.
    # Equal cardinality is checked for all tables by validate_warehouse_counts.
    cursor.execute(
        cte
        + sql.SQL(
            "SELECT EXISTS (SELECT * FROM incoming EXCEPT ALL SELECT {} FROM {})"
        ).format(identifiers(columns), target)
    )
    if cursor.fetchone()[0]:
        raise ValueError(f"Warehouse content mismatch: {table}")
    reconcile_table(cursor, table, target, SCRATCH)


def merge_table(cursor, table, frame):
    target = sql.Identifier("dw", table)
    rows, columns, cte = stage_table(cursor, table, frame)
    keys = KEYS[table]
    fields = [column for column in columns if column not in keys]
    key_join = sql.SQL(" AND ").join(
        sql.SQL("live.{} = incoming.{}").format(
            sql.Identifier(key), sql.Identifier(key)
        )
        for key in keys
    )
    difference = (
        sql.SQL("({}) IS DISTINCT FROM ({})").format(
            sql.SQL(", ").join(sql.Identifier("live", field) for field in fields),
            sql.SQL(", ").join(sql.Identifier("incoming", field) for field in fields),
        )
        if len(fields) > 1
        else sql.SQL("{} IS DISTINCT FROM {}").format(
            sql.Identifier("live", fields[0]), sql.Identifier("incoming", fields[0])
        )
    )
    if table == "fact_factura":
        cursor.execute(
            cte
            + sql.SQL(
                "SELECT EXISTS (SELECT 1 FROM incoming JOIN {} live ON {} "
                "WHERE live.updated_at > incoming.updated_at)"
            ).format(target, key_join)
        )
        if cursor.fetchone()[0]:
            raise ValueError("Stale invoice revision")

    # Separate UPDATE and INSERT to avoid consuming sequence values on updates.
    assignments = sql.SQL(", ").join(
        sql.SQL("{} = {}").format(
            sql.Identifier(field), sql.Identifier("incoming", field)
        )
        for field in fields
    )
    cursor.execute(
        cte
        + sql.SQL("UPDATE {} AS live SET {} FROM incoming WHERE {} AND {}").format(
            target, assignments, key_join, difference
        )
    )
    updated = cursor.rowcount
    cursor.execute(
        cte
        + sql.SQL(
            "INSERT INTO {} ({}) SELECT {} FROM incoming "
            "WHERE NOT EXISTS (SELECT 1 FROM {} live WHERE {})"
        ).format(target, identifiers(columns), identifiers(columns), target, key_join)
    )
    inserted = cursor.rowcount

    verify_rows(cursor, table, target, columns, cte)
    cursor.execute(sql.SQL("DROP TABLE {}").format(SCRATCH))
    return rows, {"inserted": inserted, "updated": updated}


def snapshot_tables(gold):
    datasets = {**gold["dimensions"], **gold["facts"]}
    if set(datasets) != set(KEYS):
        raise ValueError("Incomplete Gold datasets")
    return datasets


def verify_snapshot(cursor, gold):
    """Use temporary staging to compare all rows without mutating the DW."""
    datasets = snapshot_tables(gold)
    counts = {}
    for table in KEYS:
        counts[table], columns, cte = stage_table(cursor, table, datasets[table])
        verify_rows(cursor, table, sql.Identifier("dw", table), columns, cte)
        cursor.execute(sql.SQL("DROP TABLE {}").format(SCRATCH))
    validate_warehouse_counts(cursor, counts)
    return counts


def load_snapshot(cursor, gold):
    """Load a cumulative snapshot. Missing prior keys require a reviewed migration."""
    datasets = snapshot_tables(gold)
    counts = {}
    changes = {}
    for table in KEYS:
        counts[table], changes[table] = merge_table(cursor, table, datasets[table])
    # With unique source keys and exact joins, a count mismatch denotes prior
    # rows omitted from the snapshot. The caller rolls back the entire load.
    validate_warehouse_counts(cursor, counts)
    return counts, changes
