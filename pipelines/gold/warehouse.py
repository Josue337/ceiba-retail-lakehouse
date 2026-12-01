"""Load a complete approved Gold snapshot into the warehouse."""

from psycopg import sql

from pipelines.gold.loader import TABLE_COLUMNS

DELETE_ORDER = (
    "fact_ventas",
    "fact_pagos",
    "fact_factura",
    "fact_metas",
    "dim_horario_tienda",
    "dim_cliente",
    "dim_producto",
    "dim_medio_pago",
    "dim_canal",
    "dim_tienda",
    "dim_hora",
    "dim_fecha",
)

DIRECT_DIMENSIONS = (
    "dim_fecha",
    "dim_hora",
    "dim_tienda",
    "dim_producto",
    "dim_cliente",
    "dim_canal",
    "dim_medio_pago",
)

RELATIONAL_INSERTS = {
    "dim_horario_tienda": """
        INSERT INTO dw.dim_horario_tienda (
            tienda_id,
            dia_semana,
            vigente_desde,
            vigente_hasta,
            hora_apertura,
            hora_cierre,
            es_24h
        )
        SELECT
            t.tienda_id,
            s.dia_semana,
            s.vigente_desde,
            s.vigente_hasta,
            s.hora_apertura,
            s.hora_cierre,
            s.es_24h
        FROM dw_staging.dim_horario_tienda s
        JOIN dw.dim_tienda t
            ON t.cod_tienda = s.cod_tienda
    """,
    "fact_factura": """
        INSERT INTO dw.fact_factura (
            tienda_id,
            fecha_id,
            hora_id,
            canal_id,
            cliente_id,
            prefijo,
            numero,
            subtotal,
            descuento,
            iva,
            total,
            estado,
            updated_at,
            lote
        )
        SELECT
            t.tienda_id,
            s.fecha_id,
            s.hora_id,
            c.canal_id,
            cl.cliente_id,
            s.prefijo,
            s.numero,
            s.subtotal,
            s.descuento,
            s.iva,
            s.total,
            s.estado,
            s.updated_at,
            s.lote
        FROM dw_staging.fact_factura s
        JOIN dw.dim_tienda t
            ON t.cod_tienda = s.cod_tienda
        JOIN dw.dim_canal c
            ON c.cod_canal = s.cod_canal
        LEFT JOIN dw.dim_cliente cl
            ON cl.cliente_hash = s.cliente_hash
        WHERE s.cliente_hash IS NULL
            OR cl.cliente_id IS NOT NULL
    """,
    "fact_ventas": """
        INSERT INTO dw.fact_ventas (
            factura_id,
            producto_id,
            linea,
            cantidad,
            precio_unitario,
            descuento_linea,
            iva_linea,
            total_linea
        )
        SELECT
            f.factura_id,
            p.producto_id,
            s.linea,
            s.cantidad,
            s.precio_unitario,
            s.descuento_linea,
            s.iva_linea,
            s.total_linea
        FROM dw_staging.fact_ventas s
        JOIN dw.dim_tienda t
            ON t.cod_tienda = s.cod_tienda
        JOIN dw.fact_factura f
            ON f.tienda_id = t.tienda_id
            AND f.prefijo = s.prefijo
            AND f.numero = s.numero
        JOIN dw.dim_producto p
            ON p.sku = s.sku
    """,
    "fact_pagos": """
        INSERT INTO dw.fact_pagos (
            factura_id,
            medio_pago_id,
            secuencia,
            valor,
            franquicia,
            cuotas
        )
        SELECT
            f.factura_id,
            m.medio_pago_id,
            s.secuencia,
            s.valor,
            s.franquicia,
            s.cuotas
        FROM dw_staging.fact_pagos s
        JOIN dw.dim_tienda t
            ON t.cod_tienda = s.cod_tienda
        JOIN dw.fact_factura f
            ON f.tienda_id = t.tienda_id
            AND f.prefijo = s.prefijo
            AND f.numero = s.numero
        JOIN dw.dim_medio_pago m
            ON m.cod_medio_pago = s.cod_medio_pago
    """,
    "fact_metas": """
        INSERT INTO dw.fact_metas (
            tienda_id,
            mes,
            meta_venta
        )
        SELECT
            t.tienda_id,
            s.mes,
            s.meta_venta
        FROM dw_staging.fact_metas s
        JOIN dw.dim_tienda t
            ON t.cod_tienda = s.cod_tienda
    """,
}


def clear_warehouse(cursor):
    for table in DELETE_ORDER:
        cursor.execute(sql.SQL("DELETE FROM {}").format(sql.Identifier("dw", table)))


def insert_dimension(cursor, table):
    if table not in DIRECT_DIMENSIONS:
        raise ValueError("Unexpected direct dimension")

    columns = sql.SQL(", ").join(
        sql.Identifier(column) for column in TABLE_COLUMNS[table]
    )

    cursor.execute(
        sql.SQL("INSERT INTO {} ({}) SELECT {} FROM {}").format(
            sql.Identifier("dw", table),
            columns,
            columns,
            sql.Identifier("dw_staging", table),
        )
    )


def validate_warehouse_counts(cursor, expected_counts):
    actual_counts = {}

    for table in TABLE_COLUMNS:
        cursor.execute(
            sql.SQL("SELECT COUNT(*) FROM {}").format(sql.Identifier("dw", table))
        )

        actual = cursor.fetchone()[0]
        expected = expected_counts[table]

        if actual != expected:
            raise ValueError(
                f"Warehouse count mismatch: {table}; "
                f"expected={expected}; actual={actual}"
            )

        actual_counts[table] = actual

    return actual_counts


def validate_financial_totals(cursor):
    checks = (
        ("fact_factura", "subtotal"),
        ("fact_factura", "descuento"),
        ("fact_factura", "iva"),
        ("fact_factura", "total"),
        ("fact_ventas", "cantidad"),
        ("fact_ventas", "total_linea"),
        ("fact_pagos", "valor"),
        ("fact_metas", "meta_venta"),
    )

    for table, column in checks:
        totals = []

        for schema in ("dw_staging", "dw"):
            cursor.execute(
                sql.SQL("SELECT SUM({}), COUNT({}) FROM {}").format(
                    sql.Identifier(column),
                    sql.Identifier(column),
                    sql.Identifier(schema, table),
                )
            )

            totals.append(cursor.fetchone())

        if totals[0] != totals[1]:
            raise ValueError(f"Warehouse total mismatch: {table}.{column}")


def replace_warehouse(cursor, expected_counts):
    if set(expected_counts) != set(TABLE_COLUMNS):
        raise ValueError("Incomplete warehouse row counts")

    for count in expected_counts.values():
        if type(count) is not int or count < 0:
            raise ValueError("Invalid warehouse row count")

    for table in (
        "dim_tienda",
        "dim_producto",
        "fact_factura",
        "fact_ventas",
        "fact_pagos",
    ):
        if expected_counts[table] == 0:
            raise ValueError(f"Unexpected empty dataset: {table}")

    clear_warehouse(cursor)

    for table in DIRECT_DIMENSIONS:
        insert_dimension(cursor, table)

    for statement in RELATIONAL_INSERTS.values():
        cursor.execute(statement)

    counts = validate_warehouse_counts(cursor, expected_counts)

    validate_financial_totals(cursor)

    return counts
