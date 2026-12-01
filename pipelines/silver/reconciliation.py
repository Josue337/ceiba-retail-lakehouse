"""Monetary diagnostics for invoice families."""

from pyspark.sql import functions as F

from pipelines.silver.contracts import business_key
from pipelines.silver.invoice_family import FAMILY_BATCH_KEY
from pipelines.silver.validation import normalize_ingestion


def require_unique_keys(df, keys, table):
    """Reject ambiguous inputs before monetary aggregation."""
    duplicates = df.groupBy(*keys).count().filter(F.col("count") > 1)

    if duplicates.limit(1).count():
        raise ValueError(f"Non-unique reconciliation keys: {table}")


def reconcile_invoice_batches(invoices, details, payments):
    """Compare monetary totals independently for each invoice batch."""
    invoices = normalize_ingestion(invoices, "factura")
    details = normalize_ingestion(details, "detalle_factura")
    payments = normalize_ingestion(payments, "pago_factura")

    keys = list(FAMILY_BATCH_KEY)

    require_unique_keys(invoices, keys, "factura")

    require_unique_keys(
        details,
        [*business_key("detalle_factura"), "_lote"],
        "detalle_factura",
    )

    require_unique_keys(
        payments,
        [*business_key("pago_factura"), "_lote"],
        "pago_factura",
    )

    detail_totals = details.groupBy(*keys).agg(
        F.count("*").alias("detail_count"),
        F.sum("total_linea").alias("detail_total"),
    )

    payment_totals = payments.groupBy(*keys).agg(
        F.count("*").alias("payment_count"),
        F.sum("valor").alias("payment_total"),
    )

    headers = invoices.select(
        *keys,
        "estado",
        F.col("total").alias("invoice_total"),
    )

    result = (
        headers.join(detail_totals, keys, "left")
        .join(payment_totals, keys, "left")
        .fillna(
            {
                "detail_count": 0,
                "payment_count": 0,
            }
        )
    )

    return (
        result.withColumn(
            "missing_details",
            F.col("detail_count") == 0,
        )
        .withColumn(
            "missing_payments",
            F.col("payment_count") == 0,
        )
        .withColumn(
            "detail_difference",
            F.col("invoice_total") - F.col("detail_total"),
        )
        .withColumn(
            "payment_difference",
            F.col("invoice_total") - F.col("payment_total"),
        )
    )
