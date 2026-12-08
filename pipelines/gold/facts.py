"""Prepare analytical facts using validated business keys."""

from pyspark.sql import functions as F

from pipelines.gold.customers import customer_hash_function
from pipelines.gold.dimensions import require_unique
from pipelines.silver.contracts import INVOICE_KEY


def require_reference(df, reference, keys, name):
    missing = df.join(
        reference.select(*keys).distinct(),
        keys,
        "left_anti",
    )

    if missing.limit(1).count():
        raise ValueError(f"Unresolved reference: {name}")

    return df


def build_invoice_fact(invoices, secret, timestamp_basis):
    customer_hash = customer_hash_function(secret)

    utc_to_local = F.from_utc_timestamp(F.col("fecha_hora"), "America/Bogota")
    if timestamp_basis == "utc":
        local_time = utc_to_local
    elif timestamp_basis == "bogota_wall_clock":
        local_time = F.when(F.col("_lote") == "03", utc_to_local).otherwise(
            F.col("fecha_hora")
        )
    else:
        raise ValueError("Unapproved invoice timestamp basis")

    result = (
        invoices.withColumn("_local_time", local_time)
        .withColumn(
            "fecha_id",
            F.date_format("_local_time", "yyyyMMdd").cast("int"),
        )
        .withColumn(
            "hora_id",
            (F.hour("_local_time") * 60 + F.minute("_local_time")).cast("smallint"),
        )
        .withColumn(
            "cliente_hash",
            customer_hash(
                F.col("cliente_tipo_doc"),
                F.col("cliente_num_doc"),
            ),
        )
        .select(
            *INVOICE_KEY,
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
            F.col("_lote").alias("lote"),
        )
    )

    return require_unique(
        result,
        list(INVOICE_KEY),
        "fact_factura",
    )


def build_sales_fact(details):
    result = details.select(
        *INVOICE_KEY,
        "linea",
        "sku",
        "cantidad",
        "precio_unitario",
        "descuento_linea",
        "iva_linea",
        "total_linea",
    )

    return require_unique(
        result,
        [*INVOICE_KEY, "linea"],
        "fact_ventas",
    )


def build_payment_fact(payments):
    result = payments.select(
        *INVOICE_KEY,
        "secuencia",
        "cod_medio_pago",
        "valor",
        "franquicia",
        "cuotas",
    )

    return require_unique(
        result,
        [*INVOICE_KEY, "secuencia"],
        "fact_pagos",
    )


def build_target_fact(targets, stores):
    result = targets.select(
        F.col("codigo_tienda").alias("cod_tienda"),
        "mes",
        "meta_venta",
    )

    require_unique(
        result,
        ["cod_tienda", "mes"],
        "fact_metas",
    )

    store_keys = stores.select("cod_tienda").distinct()

    return {
        "matched": result.join(
            store_keys,
            "cod_tienda",
            "left_semi",
        ),
        "unmatched": result.join(
            store_keys,
            "cod_tienda",
            "left_anti",
        ),
    }


def build_facts(
    invoices,
    details,
    payments,
    targets,
    dimensions,
    secret,
    timestamp_basis,
):
    spark = invoices.sparkSession

    if spark.conf.get("spark.sql.session.timeZone") != "UTC":
        raise ValueError("Spark session timezone must be UTC")

    invoice_fact = build_invoice_fact(invoices, secret, timestamp_basis)

    sales_fact = build_sales_fact(details)
    payment_fact = build_payment_fact(payments)

    require_reference(
        invoice_fact,
        dimensions["dim_tienda"],
        ["cod_tienda"],
        "invoice store",
    )

    require_reference(
        invoice_fact,
        dimensions["dim_fecha"],
        ["fecha_id"],
        "invoice date",
    )

    require_reference(
        invoice_fact,
        dimensions["dim_hora"],
        ["hora_id"],
        "invoice time",
    )

    require_reference(
        invoice_fact,
        dimensions["dim_canal"],
        ["cod_canal"],
        "invoice channel",
    )

    require_reference(
        invoice_fact.filter(F.col("cliente_hash").isNotNull()),
        dimensions["dim_cliente"],
        ["cliente_hash"],
        "invoice customer",
    )

    require_reference(
        sales_fact,
        invoice_fact,
        list(INVOICE_KEY),
        "sales invoice",
    )

    require_reference(
        sales_fact,
        dimensions["dim_producto"],
        ["sku"],
        "sales product",
    )

    require_reference(
        payment_fact,
        invoice_fact,
        list(INVOICE_KEY),
        "payment invoice",
    )

    require_reference(
        payment_fact,
        dimensions["dim_medio_pago"],
        ["cod_medio_pago"],
        "payment method",
    )

    target_result = build_target_fact(
        targets,
        dimensions["dim_tienda"],
    )

    return {
        "fact_factura": invoice_fact,
        "fact_ventas": sales_fact,
        "fact_pagos": payment_fact,
        "fact_metas": target_result["matched"],
        "unmatched_targets": target_result["unmatched"],
    }
