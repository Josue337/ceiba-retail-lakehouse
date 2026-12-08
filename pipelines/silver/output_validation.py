"""Quality gates for complete Silver outputs."""

from pyspark.sql import functions as F

from pipelines.silver.contracts import (
    CATALOG_TABLES,
    CONTRACTS,
    FAMILY_TABLES,
    business_key,
)
from pipelines.silver.publication import validate_family_candidates
from pipelines.silver.september_quality import validate_september_outputs
from pipelines.silver.validation import normalize_ingestion


def require_empty(frame, message):
    if frame.limit(1).count():
        raise ValueError(message)


def validate_operational_outputs(silver):
    """Validate operational tables before output preparation."""
    expected = set(CONTRACTS) - FAMILY_TABLES

    clean = silver["clean_non_family_tables"]
    audit = silver["non_family_audit"]

    if set(clean) != expected:
        raise ValueError("Incomplete non-family Silver tables")

    if set(audit) != expected:
        raise ValueError("Incomplete non-family Silver audit")

    validated = {}

    for table in sorted(expected):
        frame = normalize_ingestion(clean[table], table)

        if "conflicts" not in audit[table]:
            raise ValueError(f"Missing conflict diagnostics: {table}")

        require_empty(
            audit[table]["conflicts"],
            f"Unresolved non-family conflicts: {table}",
        )

        keys = list(business_key(table))

        for key in keys:
            require_empty(
                frame.filter(
                    F.col(key).isNull()
                    | (F.length(F.trim(F.col(key).cast("string"))) == 0)
                ),
                f"Invalid business key: {table}.{key}",
            )

        require_empty(
            frame.groupBy(*keys).count().filter(F.col("count") > 1),
            f"Duplicate business key: {table}",
        )

        validated[table] = frame

    families = validate_family_candidates(silver)

    validated.update(families["validated_tables"])

    if set(validated) != set(CONTRACTS):
        raise ValueError("Incomplete operational output inventory")

    catalogs = silver["catalogs"]

    if set(catalogs) != CATALOG_TABLES:
        raise ValueError("Incomplete Silver catalogs")

    if silver.get("september_included"):
        validate_september_outputs(validated, catalogs)

    return {
        "operational": validated,
        "catalogs": catalogs,
        "operational_validation_passed": True,
        "publication_ready": False,
    }
