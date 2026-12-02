"""Batch-level deduplication of invoice children."""

from pyspark.sql import Window
from pyspark.sql import functions as F

from pipelines.silver.contracts import (
    CHILD_TABLES,
    business_key,
    expected_columns,
)
from pipelines.silver.invoice_family import (
    conflicting_child_keys,
)
from pipelines.silver.validation import normalize_ingestion


def deduplicate_children_by_batch(df, table):
    """Preserve unique candidates, duplicates and conflicting rows."""
    if table not in CHILD_TABLES:
        raise ValueError("Only invoice child tables are supported")

    df = normalize_ingestion(df, table)

    keys = [*business_key(table), "_lote"]
    columns = list(expected_columns(table))

    conflict_keys = conflicting_child_keys(df, table)

    conflicts = df.join(
        conflict_keys,
        keys,
        "inner",
    ).select(*columns)

    eligible = df.join(
        conflict_keys,
        keys,
        "left_anti",
    )

    order = Window.partitionBy(*keys).orderBy(
        F.col("_fecha_ingesta").desc_nulls_last(),
        F.col("_origen").asc_nulls_last(),
        F.col("_fuente").asc_nulls_last(),
        F.col("_hash_registro").asc_nulls_last(),
    )

    ranked = eligible.withColumn(
        "_silver_rank",
        F.row_number().over(order),
    )

    candidates = ranked.filter(F.col("_silver_rank") == 1).select(*columns)

    duplicates = ranked.filter(F.col("_silver_rank") > 1).select(*columns)

    return {
        "candidates": candidates,
        "duplicates": duplicates,
        "conflicts": conflicts,
    }
