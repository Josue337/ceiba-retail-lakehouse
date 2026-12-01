"""Invoice family diagnostics before Silver consolidation."""

from pyspark.sql import functions as F

from pipelines.silver.contracts import (
    INVOICE_KEY,
    business_columns,
    business_key,
)
from pipelines.silver.deduplication import deduplicate
from pipelines.silver.validation import normalize_ingestion

FAMILY_BATCH_KEY = (*INVOICE_KEY, "_lote")


def business_payload(table):
    """Build a deterministic representation of business content."""
    return F.to_json(
        F.struct(*[F.col(name) for name in business_columns(table)]),
        {"ignoreNullFields": "false"},
    )


def conflicting_child_keys(df, table):
    """Detect contradictory child records within the same batch."""
    keys = [*business_key(table), "_lote"]

    return (
        df.withColumn(
            "_silver_payload",
            business_payload(table),
        )
        .groupBy(*keys)
        .agg(F.countDistinct("_silver_payload").alias("_distinct_payloads"))
        .filter(F.col("_distinct_payloads") > 1)
        .select(*keys)
    )


def orphan_children(children, invoices):
    """Find children without an invoice in the same batch."""
    keys = list(FAMILY_BATCH_KEY)

    parents = invoices.select(*keys).distinct()

    return children.join(
        parents,
        keys,
        "left_anti",
    ).select(*children.columns)


def ambiguous_parent_batches(invoices):
    """Detect batches containing multiple parent versions."""
    keys = list(FAMILY_BATCH_KEY)

    return (
        invoices.withColumn(
            "_silver_payload",
            business_payload("factura"),
        )
        .groupBy(*keys)
        .agg(F.countDistinct("_silver_payload").alias("_distinct_versions"))
        .filter(F.col("_distinct_versions") > 1)
        .select(*keys)
    )


def analyze_invoice_families(invoices, details, payments):
    """Validate inputs and identify family-level anomalies."""
    invoices = normalize_ingestion(invoices, "factura")

    details = normalize_ingestion(details, "detalle_factura")

    payments = normalize_ingestion(payments, "pago_factura")

    parent_result = deduplicate(invoices, "factura")

    detail_conflicts = conflicting_child_keys(details, "detalle_factura")

    payment_conflicts = conflicting_child_keys(payments, "pago_factura")

    return {
        "invoice_candidates": parent_result["clean"],
        "invoice_conflicts": parent_result["conflicts"],
        "invoice_duplicates": parent_result["duplicates"],
        "invoice_superseded": parent_result["superseded"],
        "ambiguous_parent_batches": (ambiguous_parent_batches(invoices)),
        "detail_conflict_keys": detail_conflicts,
        "payment_conflict_keys": payment_conflicts,
        "orphan_details": orphan_children(details, invoices),
        "orphan_payments": orphan_children(payments, invoices),
    }
