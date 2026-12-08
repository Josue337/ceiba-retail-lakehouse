"""Stream Gold datasets into PostgreSQL staging tables."""

from datetime import UTC, datetime, time

WAREHOUSE_MODEL_VERSION = "optimized-v1"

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

TABLE_COLUMNS = {
    "dim_fecha": (
        "fecha_id",
        "fecha",
        "anio",
        "mes",
        "trimestre",
        "dia",
        "dia_semana",
        "es_fin_semana",
        "es_festivo",
        "nombre_festivo",
    ),
    "dim_hora": (
        "hora_id",
        "hora",
        "minuto",
        "franja_horaria",
    ),
    "dim_tienda": (
        "cod_tienda",
        "nombre",
        "formato",
        "cod_zona",
        "zona",
        "cod_municipio_dane",
        "municipio",
        "departamento",
        "region",
        "latitud",
        "longitud",
        "area_venta_m2",
        "estado",
        "fecha_apertura",
        "fecha_cierre",
    ),
    "dim_producto": (
        "sku",
        "descripcion",
        "cod_categoria",
        "categoria",
        "categoria_padre",
        "cod_marca",
        "marca",
        "es_marca_propia",
        "unidad_medida",
        "es_granel",
        "tarifa_iva",
        "activo",
    ),
    "dim_cliente": (
        "cliente_hash",
        "cod_municipio_dane",
        "genero",
    ),
    "dim_canal": (
        "cod_canal",
        "nombre",
        "es_digital",
    ),
    "dim_medio_pago": (
        "cod_medio_pago",
        "nombre",
        "tipo",
    ),
    "dim_horario_tienda": (
        "cod_tienda",
        "dia_semana",
        "vigente_desde",
        "vigente_hasta",
        "hora_apertura",
        "hora_cierre",
        "es_24h",
    ),
    "fact_factura": (
        "cod_tienda",
        "prefijo",
        "numero",
        "fecha_id",
        "hora_id",
        "cod_canal",
        "cliente_hash",
        "subtotal",
        "descuento",
        "iva",
        "total",
        "estado",
        "updated_at",
        "lote",
    ),
    "fact_ventas": (
        "cod_tienda",
        "prefijo",
        "numero",
        "linea",
        "sku",
        "cantidad",
        "precio_unitario",
        "descuento_linea",
        "iva_linea",
        "total_linea",
    ),
    "fact_pagos": (
        "cod_tienda",
        "prefijo",
        "numero",
        "secuencia",
        "cod_medio_pago",
        "valor",
        "franquicia",
        "cuotas",
    ),
    "fact_metas": (
        "cod_tienda",
        "mes",
        "meta_venta",
    ),
}


def staging_identifier(table):
    from psycopg import sql

    if table not in TABLE_COLUMNS:
        raise ValueError("Unexpected staging table")

    return sql.Identifier("dw_staging", table)


def clear_staging(cursor):
    from psycopg import sql

    for table in TABLE_COLUMNS:
        cursor.execute(sql.SQL("DELETE FROM {}").format(staging_identifier(table)))


def normalize_value(column, value):
    if column == "updated_at" and isinstance(value, datetime):
        # PySpark emits driver-local datetimes; staging stores UTC wall time.
        return value.astimezone(UTC).replace(tzinfo=None)

    if column in {"hora_apertura", "hora_cierre"}:
        if isinstance(value, str):
            value = time.fromisoformat(value)

        if isinstance(value, time) and value.tzinfo is not None:
            raise ValueError("Unexpected schedule timezone")

    return value


def copy_dataframe(cursor, table, dataframe, *, target=None):
    if target is None:
        target = staging_identifier(table)
    from psycopg import sql

    columns = TABLE_COLUMNS[table]

    if len(dataframe.columns) != len(columns) or set(dataframe.columns) != set(columns):
        raise ValueError(f"Invalid Gold columns: {table}")

    statement = sql.SQL("COPY {} ({}) FROM STDIN").format(
        target,
        sql.SQL(", ").join(sql.Identifier(column) for column in columns),
    )

    expected_rows = dataframe.count()
    written_rows = 0

    with cursor.copy(statement) as copy:
        for row in dataframe.select(*columns).toLocalIterator(prefetchPartitions=False):
            values = tuple(
                normalize_value(column, value)
                for column, value in zip(columns, row, strict=True)
            )

            copy.write_row(values)
            written_rows += 1

    cursor.execute(sql.SQL("SELECT COUNT(*) FROM {}").format(target))

    actual_rows = cursor.fetchone()[0]

    if not expected_rows == written_rows == actual_rows:
        raise ValueError(f"Staging row count mismatch: {table}")

    return actual_rows


def stage_gold(cursor, gold):
    if gold.get("publication_ready") is not True:
        raise ValueError("Gold publication is not approved")

    dimensions = gold["dimensions"]
    facts = gold["facts"]

    expected_dimensions = {name for name in TABLE_COLUMNS if name.startswith("dim_")}

    expected_facts = {name for name in TABLE_COLUMNS if name.startswith("fact_")}

    if set(dimensions) != expected_dimensions:
        raise ValueError("Incomplete Gold dimensions")

    if set(facts) != expected_facts:
        raise ValueError("Incomplete Gold facts")

    datasets = {**dimensions, **facts}

    clear_staging(cursor)

    counts = {}

    for table in TABLE_COLUMNS:
        counts[table] = copy_dataframe(
            cursor,
            table,
            datasets[table],
        )

    return counts
