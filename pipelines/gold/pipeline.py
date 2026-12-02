"""Coordinate dimensional transformations from approved Silver data."""

from pipelines.gold.customers import build_customer_dimension
from pipelines.gold.dimensions import (
    build_dimensions,
    require_unique,
)
from pipelines.gold.facts import (
    build_facts,
    require_reference,
)

DIMENSION_NAMES = frozenset(
    {
        "dim_fecha",
        "dim_hora",
        "dim_tienda",
        "dim_producto",
        "dim_cliente",
        "dim_canal",
        "dim_medio_pago",
        "dim_horario_tienda",
    }
)

FACT_NAMES = frozenset(
    {
        "fact_factura",
        "fact_ventas",
        "fact_pagos",
        "fact_metas",
    }
)


def validate_runtime(spark):
    if spark.conf.get("spark.sql.session.timeZone") != "UTC":
        raise ValueError("Spark session timezone must be UTC")

    if spark.conf.get("spark.sql.ansi.enabled") != "true":
        raise ValueError("Spark ANSI mode is required")


def prepare_gold(
    spark,
    silver,
    secret,
    timestamp_basis,
):
    validate_runtime(spark)

    if silver.get("publication_ready") is not True:
        raise ValueError("Silver publication is not ready")

    if silver.get("family_publication_ready") is not True:
        raise ValueError("Invoice families are not approved")

    return transform_gold(spark, silver, secret, timestamp_basis)


def transform_gold(spark, silver, secret, timestamp_basis):
    """Transform tables already verified by the calling publication adapter."""
    validate_runtime(spark)
    families = silver["final_family_tables"]

    if set(families) != {
        "factura",
        "detalle_factura",
        "pago_factura",
    }:
        raise ValueError("Incomplete final invoice families")

    dimensions = build_dimensions(spark, silver)

    dimensions["dim_cliente"] = build_customer_dimension(
        silver["clean_non_family_tables"]["cliente"],
        secret,
    )

    require_reference(
        dimensions["dim_horario_tienda"],
        dimensions["dim_tienda"],
        ["cod_tienda"],
        "store schedule",
    )

    facts = build_facts(
        families["factura"],
        families["detalle_factura"],
        families["pago_factura"],
        silver["catalogs"]["metas_venta"],
        dimensions,
        secret,
        timestamp_basis,
    )

    unmatched_targets = facts.pop("unmatched_targets")

    if set(dimensions) != DIMENSION_NAMES:
        raise ValueError("Incomplete Gold dimensions")

    if set(facts) != FACT_NAMES:
        raise ValueError("Incomplete Gold facts")

    require_unique(
        facts["fact_metas"],
        ["cod_tienda", "mes"],
        "fact_metas",
    )

    return {
        "dimensions": dimensions,
        "facts": facts,
        "audit": {
            "unmatched_targets": unmatched_targets,
        },
        "publication_ready": False,
    }
