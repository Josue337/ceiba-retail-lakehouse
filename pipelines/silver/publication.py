"""Validate Silver invoice families before publication."""

from functools import reduce
from operator import or_

from pyspark.sql import functions as F

from pipelines.silver.contracts import (
    BRONZE_BATCH_PRIORITY,
    FAMILY_TABLES,
    INVOICE_KEY,
    business_key,
)
from pipelines.silver.reconciliation import reconcile_invoice_batches

ALLOWED_SOURCE_BATCHES = tuple(BRONZE_BATCH_PRIORITY)


def require_empty(frame, message):
    """Reject a dataset containing invalid records."""
    if frame.limit(1).count():
        raise ValueError(message)


def validate_business_keys(frame, table):
    """Require complete and unique business keys."""
    keys = list(business_key(table))

    null_key = reduce(
        or_,
        (F.col(key).isNull() for key in keys),
    )

    require_empty(
        frame.filter(null_key),
        f"Null business key: {table}",
    )

    require_empty(
        frame.groupBy(*keys).count().filter(F.col("count") > 1),
        f"Duplicate business key: {table}",
    )


def validate_source_batches(frame, table, *, include_september=False):
    """Reject unauthorized source batches."""
    allowed = (
        ALLOWED_SOURCE_BATCHES if include_september else ("historical", "01", "02")
    )
    require_empty(
        frame.filter(F.col("_lote").isNull() | ~F.col("_lote").isin(*allowed)),
        f"Unauthorized source batch: {table}",
    )


def validate_family_candidates(silver):
    """Validate selected families without authorizing publication."""
    selection = silver["family_selection"]

    require_empty(
        selection["pending_reconciliation"],
        "Unresolved invoice families",
    )

    tables = selection["candidate_tables"]

    if set(tables) != FAMILY_TABLES:
        raise ValueError("Incomplete invoice family tables")

    for table, frame in tables.items():
        validate_business_keys(frame, table)
        validate_source_batches(
            frame, table, include_september=silver.get("september_included", False)
        )

    invoices = tables["factura"]

    if not invoices.limit(1).count():
        raise ValueError("Empty invoice publication")

    invoice_keys = list(INVOICE_KEY)

    batch_keys = [*invoice_keys, "_lote"]

    parents = invoices.select(*batch_keys)

    for table in ("detalle_factura", "pago_factura"):
        children = tables[table].select(*batch_keys)

        require_empty(
            children.join(
                parents,
                batch_keys,
                "left_anti",
            ),
            f"Orphan or cross-batch records: {table}",
        )

        require_empty(
            parents.join(
                children,
                batch_keys,
                "left_anti",
            ),
            f"Missing invoice children: {table}",
        )

    reconciliation = selection["accepted_reconciliation"]

    invalid_reconciliation = ~F.coalesce(
        (~F.col("missing_details"))
        & (~F.col("missing_payments"))
        & (F.col("detail_difference") == 0)
        & (F.col("payment_difference") == 0),
        F.lit(False),
    )

    require_empty(
        reconciliation.filter(invalid_reconciliation),
        "Invalid accepted reconciliation",
    )

    require_empty(
        reconciliation.groupBy(*batch_keys).count().filter(F.col("count") > 1),
        "Duplicate reconciliation records",
    )

    reconciliation_keys = reconciliation.select(*batch_keys)

    require_empty(
        parents.join(
            reconciliation_keys,
            batch_keys,
            "left_anti",
        ),
        "Missing accepted reconciliation",
    )

    require_empty(
        reconciliation_keys.join(
            parents,
            batch_keys,
            "left_anti",
        ),
        "Unexpected accepted reconciliation",
    )

    independently_reconciled = reconcile_invoice_batches(
        tables["factura"],
        tables["detalle_factura"],
        tables["pago_factura"],
    )

    independent_validity = F.coalesce(
        (~F.col("missing_details"))
        & (~F.col("missing_payments"))
        & (F.col("detail_difference") == 0)
        & (F.col("payment_difference") == 0),
        F.lit(False),
    )

    require_empty(
        independently_reconciled.filter(~independent_validity),
        "Independent monetary reconciliation failed",
    )

    require_empty(
        parents.join(
            independently_reconciled.select(*batch_keys),
            batch_keys,
            "left_anti",
        ),
        "Missing independent reconciliation",
    )

    return {
        "validated_tables": tables,
        "row_counts": {table: frame.count() for table, frame in sorted(tables.items())},
        "family_validation_passed": True,
        "family_publication_ready": False,
        "publication_ready": False,
    }
