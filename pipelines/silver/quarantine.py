"""Validate explicitly authorized invoice family quarantine."""

from pyspark.sql import functions as F

from pipelines.silver.contracts import INVOICE_KEY
from pipelines.silver.publication import (
    FAMILY_TABLES,
    require_empty,
)

AUTHORIZED_REASONS = (
    "INVOICE_CONFLICT",
    "AMBIGUOUS_PARENT_BATCH",
)


def validate_quarantine(silver, authorized_keys):
    """Reject any unexpected family exclusion."""
    keys = list(INVOICE_KEY)

    issues = silver["family_issues"]

    authorized_keys = authorized_keys.select(*keys)

    require_empty(
        authorized_keys.filter(
            F.col("cod_tienda").isNull()
            | F.col("prefijo").isNull()
            | F.col("numero").isNull()
        ),
        "Null authorized quarantine key",
    )

    require_empty(
        authorized_keys.groupBy(*keys).count().filter(F.col("count") > 1),
        "Duplicate authorized quarantine key",
    )

    require_empty(
        issues.filter(
            F.col("_lote").isNull()
            | (F.col("_lote") != "02")
            | F.col("reason").isNull()
            | ~F.col("reason").isin(*AUTHORIZED_REASONS)
        ),
        "Unauthorized quarantine reason or batch",
    )

    affected = issues.select(*keys).distinct()

    require_empty(
        affected.join(
            authorized_keys,
            keys,
            "left_anti",
        ),
        "Unauthorized invoice family exclusion",
    )

    require_empty(
        authorized_keys.join(
            affected,
            keys,
            "left_anti",
        ),
        "Expected quarantine family not found",
    )

    review = silver["family_review"]

    if set(review) != FAMILY_TABLES:
        raise ValueError("Incomplete quarantine tables")

    selected = silver["family_selection"]["candidate_tables"]

    if set(selected) != FAMILY_TABLES:
        raise ValueError("Incomplete selected family tables")

    for table in sorted(FAMILY_TABLES):
        require_empty(
            review[table].join(
                authorized_keys,
                keys,
                "left_anti",
            ),
            f"Unauthorized quarantined records: {table}",
        )

        require_empty(
            selected[table].join(
                authorized_keys,
                keys,
                "left_semi",
            ),
            f"Quarantined family remains selected: {table}",
        )

        require_empty(
            authorized_keys.join(
                review[table].select(*keys).distinct(),
                keys,
                "left_anti",
            ),
            f"Missing quarantine evidence: {table}",
        )

    return {
        "quarantine_validation_passed": True,
        "family_count": affected.count(),
        "row_counts": {table: frame.count() for table, frame in sorted(review.items())},
    }
