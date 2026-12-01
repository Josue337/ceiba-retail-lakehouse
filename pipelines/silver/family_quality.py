"""Family-level quality diagnostics for Silver invoices."""

from functools import reduce

from pyspark.sql import functions as F

from pipelines.silver.contracts import INVOICE_KEY

ANOMALY_SOURCES = {
    "invoice_conflicts": "INVOICE_CONFLICT",
    "ambiguous_parent_batches": "AMBIGUOUS_PARENT_BATCH",
    "detail_conflict_keys": "DETAIL_CONFLICT",
    "payment_conflict_keys": "PAYMENT_CONFLICT",
    "orphan_details": "ORPHAN_DETAIL",
    "orphan_payments": "ORPHAN_PAYMENT",
}


def family_issues(diagnostics):
    """Preserve each affected family, batch and anomaly reason."""
    frames = []

    for source, reason in ANOMALY_SOURCES.items():
        frame = diagnostics[source].select(
            *INVOICE_KEY,
            "_lote",
            F.lit(reason).alias("reason"),
        )

        frames.append(frame)

    return reduce(
        lambda left, right: left.unionByName(right),
        frames,
    ).distinct()


def summarize_family_issues(issues):
    """Produce one diagnostic summary per affected invoice."""
    return issues.groupBy(*INVOICE_KEY).agg(
        F.sort_array(F.collect_set("reason")).alias("reasons"),
        F.sort_array(F.collect_set("_lote")).alias("affected_batches"),
        F.count("*").alias("issue_count"),
    )


def split_by_family_issues(df, issues):
    """Separate records for review without losing original data."""
    keys = list(INVOICE_KEY)

    affected = issues.select(*keys).distinct()

    return {
        "without_detected_issues": df.join(
            affected,
            keys,
            "left_anti",
        ).select(*df.columns),
        "requires_review": df.join(
            affected,
            keys,
            "left_semi",
        ).select(*df.columns),
    }
