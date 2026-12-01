"""Deterministic business-key deduplication for Silver."""

from pyspark.sql import Window
from pyspark.sql import functions as F

from pipelines.silver.contracts import (
    CHILD_TABLES,
    business_columns,
    business_key,
    expected_columns,
    version_column,
)


def deduplicate(df, table):
    """Return clean rows, conflicts, duplicates and superseded rows."""
    if table in CHILD_TABLES:
        raise ValueError("Invoice children require parent-aware processing")

    keys = list(business_key(table))
    columns = list(expected_columns(table))
    version = version_column(table)

    if set(df.columns) != set(columns):
        raise ValueError(f"Unexpected Silver columns: {table}")

    df = df.select(*columns)

    payload = F.to_json(
        F.struct(*[F.col(name) for name in business_columns(table)]),
        {"ignoreNullFields": "false"},
    )

    prepared = df.withColumn(
        "_silver_payload",
        payload,
    )

    partition = Window.partitionBy(*keys)

    if version:
        prepared = prepared.withColumn(
            "_silver_latest",
            F.max(version).over(partition),
        )

        superseded = prepared.filter(F.col(version) < F.col("_silver_latest"))

        candidates = prepared.filter(F.col(version) == F.col("_silver_latest"))
    else:
        candidates = prepared
        superseded = prepared.limit(0)

    conflict_keys = (
        candidates.groupBy(*keys)
        .agg(F.countDistinct("_silver_payload").alias("_silver_versions"))
        .filter(F.col("_silver_versions") > 1)
        .select(*keys)
    )

    conflicts = candidates.join(
        conflict_keys,
        keys,
        "inner",
    )

    eligible = candidates.join(
        conflict_keys,
        keys,
        "left_anti",
    )

    batch_priority = (
        F.when(F.col("_lote") == "lote_02", 2)
        .when(F.col("_lote") == "lote_01", 1)
        .otherwise(0)
    )

    order = partition.orderBy(
        batch_priority.desc(),
        F.col("_fecha_ingesta").desc_nulls_last(),
        F.col("_origen").asc_nulls_last(),
        F.col("_fuente").asc_nulls_last(),
        F.col("_hash_registro").asc_nulls_last(),
    )

    ranked = eligible.withColumn(
        "_silver_rank",
        F.row_number().over(order),
    )

    clean = ranked.filter(F.col("_silver_rank") == 1)

    duplicates = ranked.filter(F.col("_silver_rank") > 1)

    return {
        "clean": clean.select(*columns),
        "conflicts": conflicts.select(*columns),
        "duplicates": duplicates.select(*columns),
        "superseded": superseded.select(*columns),
    }
