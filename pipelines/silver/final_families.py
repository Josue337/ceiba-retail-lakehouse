"""Select coherent invoice family candidates."""

from pyspark.sql import functions as F

from pipelines.silver.contracts import INVOICE_KEY

BATCH_KEY = [*INVOICE_KEY, "_lote"]


def select_family_candidates(consolidated, *, retain_family_frame=None):
    """Select same-batch families without authorizing publication."""
    invoices = consolidated["invoice_candidates"]["clean"]

    details = consolidated["detail_candidates"]["candidates"]

    payments = consolidated["payment_candidates"]["candidates"]

    reconciliation = consolidated["reconciliation_by_batch"]

    selected_keys = invoices.select(*BATCH_KEY)

    selected_reconciliation = selected_keys.join(
        reconciliation,
        BATCH_KEY,
        "left",
    )

    if retain_family_frame is not None:
        retain_family_frame(selected_reconciliation)

    consistent = F.coalesce(
        (~F.col("missing_details"))
        & (~F.col("missing_payments"))
        & (F.col("detail_difference") == 0)
        & (F.col("payment_difference") == 0),
        F.lit(False),
    )

    accepted = selected_reconciliation.filter(consistent)

    pending = selected_reconciliation.filter(~consistent)

    accepted_keys = accepted.select(*BATCH_KEY)

    pending_keys = pending.select(*BATCH_KEY)

    sources = {
        "factura": invoices,
        "detalle_factura": details,
        "pago_factura": payments,
    }

    candidates = {
        table: frame.join(
            accepted_keys,
            BATCH_KEY,
            "left_semi",
        )
        for table, frame in sources.items()
    }

    pending_families = {
        table: frame.join(
            pending_keys,
            BATCH_KEY,
            "left_semi",
        )
        for table, frame in sources.items()
    }

    return {
        "candidate_tables": candidates,
        "pending_families": pending_families,
        "accepted_reconciliation": accepted,
        "pending_reconciliation": pending,
        "family_publication_ready": False,
    }
