"""Validate the September masters and references against consolidated Silver."""

from functools import reduce
from operator import and_

from pyspark.sql import functions as F

from pipelines.silver.publication import require_empty


def september_rows(frame):
    return frame.filter(F.col("_lote") == "03")


def require_reference(frame, master, keys, name, *, optional=False):
    candidate = september_rows(frame)
    if optional:
        all_null = reduce(and_, (F.col(key).isNull() for key in keys))
        candidate = candidate.filter(~all_null)
    require_empty(
        candidate.join(master.select(*keys).distinct(), list(keys), "left_anti"),
        f"Unresolved September reference: {name}",
    )


def validate_schedules(schedules):
    current = september_rows(schedules)
    start, end = F.col("vigente_desde"), F.col("vigente_hasta")
    opening, closing = F.col("hora_apertura"), F.col("hora_cierre")
    invalid = (
        (~F.col("dia_semana").between(1, 7))
        | (end < start)
        | (opening.isNull() != closing.isNull())
        | (~F.col("es_24h") & (opening.isNull() | (opening == closing)))
    )
    require_empty(current.filter(invalid), "Invalid September schedule dates or hours")

    # Intervals are inclusive dates for the opening weekday. Overnight hours
    # do not change the effective dates or turn into another weekday's key.
    a, b = current.alias("a"), schedules.alias("b")
    require_empty(
        a.join(
            b,
            (F.col("a.cod_tienda") == F.col("b.cod_tienda"))
            & (F.col("a.dia_semana") == F.col("b.dia_semana"))
            & (F.col("a.vigente_desde") != F.col("b.vigente_desde"))
            & (
                F.col("a.vigente_hasta").isNull()
                | (F.col("b.vigente_desde") <= F.col("a.vigente_hasta"))
            )
            & (
                F.col("b.vigente_hasta").isNull()
                | (F.col("a.vigente_desde") <= F.col("b.vigente_hasta"))
            ),
            "left_semi",
        ),
        "Overlapping September schedule validity",
    )


def validate_september_outputs(tables, catalogs):
    stores, registers = tables["tienda"], tables["caja"]
    schedules, invoices = tables["horario_tienda"], tables["factura"]
    municipality = catalogs["divipola_geografia"].select(
        F.col("codigo_municipio").alias("cod_municipio_dane")
    )
    require_reference(stores, tables["zona_comercial"], ("cod_zona",), "store zone")
    require_reference(
        stores, municipality, ("cod_municipio_dane",), "store municipality"
    )
    require_reference(
        tables["cliente"],
        municipality,
        ("cod_municipio_dane",),
        "customer municipality",
        optional=True,
    )
    for table in ("caja", "horario_tienda", "factura"):
        require_reference(tables[table], stores, ("cod_tienda",), f"{table} store")
    validate_schedules(schedules)
    require_reference(
        invoices.filter(F.col("num_caja").isNotNull()),
        registers,
        ("cod_tienda", "num_caja"),
        "invoice register",
    )
    require_reference(
        invoices, tables["canal_venta"], ("cod_canal",), "invoice channel"
    )
    customers = tables["cliente"].select(
        F.col("tipo_documento").alias("cliente_tipo_doc"),
        F.col("numero_documento").alias("cliente_num_doc"),
    )
    require_reference(
        invoices,
        customers,
        ("cliente_tipo_doc", "cliente_num_doc"),
        "invoice customer",
        optional=True,
    )
    require_reference(
        tables["detalle_factura"], tables["producto"], ("sku",), "detail product"
    )
    require_reference(
        tables["pago_factura"],
        tables["medio_pago"],
        ("cod_medio_pago",),
        "payment method",
    )
    require_empty(
        september_rows(invoices).filter(
            F.col("subtotal") - F.col("descuento") + F.col("iva") != F.col("total")
        ),
        "September invoice subtotal does not reconcile",
    )
