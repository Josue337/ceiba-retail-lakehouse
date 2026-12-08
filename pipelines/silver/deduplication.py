"""Deterministic business-key deduplication for Silver."""

from pyspark.sql import Window
from pyspark.sql import functions as F

from pipelines.silver.contracts import (
    BRONZE_BATCH_PRIORITY,
    CHILD_TABLES,
    business_columns,
    business_key,
    expected_columns,
    version_column,
)
from pipelines.silver.validation import validate_structure


def close_historical_schedules(prepared, keys):
    """An explicit end date may close an otherwise identical open schedule."""
    clocks = ("hora_apertura", "hora_cierre", "es_24h")
    closures = prepared.filter(
        (F.col("_lote") == "03") & F.col("vigente_hasta").isNotNull()
    ).select(*keys, *clocks)
    historical = prepared.filter(
        (F.col("_lote") == "historical") & F.col("vigente_hasta").isNull()
    )
    condition = F.lit(True)
    for name in (*keys, *clocks):
        condition &= F.col(f"old.{name}").eqNullSafe(F.col(f"new.{name}"))
    left = historical.alias("old")
    right = closures.alias("new")
    superseded = left.join(right, condition, "left_semi")
    remaining_open = left.join(right, condition, "left_anti")
    other_rows = prepared.filter(
        (F.col("_lote") != "historical") | F.col("vigente_hasta").isNotNull()
    )
    return other_rows.unionByName(remaining_open), superseded


def deduplicate(df, table, *, september_masters=False):
    """Return clean rows, conflicts, duplicates and superseded rows."""
    if table in CHILD_TABLES:
        raise ValueError("Invoice children require parent-aware processing")

    keys = list(business_key(table))
    columns = list(expected_columns(table))
    version = version_column(table)

    df = validate_structure(df, table)

    payload = F.to_json(
        F.struct(*[F.col(name) for name in business_columns(table)]),
        {"ignoreNullFields": "false"},
    )

    prepared = df.withColumn(
        "_silver_payload",
        payload,
    )

    partition = Window.partitionBy(*keys)
    priority_map = F.create_map(
        *[
            expression
            for batch, priority in BRONZE_BATCH_PRIORITY.items()
            for expression in (F.lit(batch), F.lit(priority))
        ]
    )
    batch_priority = F.element_at(priority_map, F.col("_lote"))

    if version:
        prepared = prepared.withColumn(
            "_silver_latest",
            F.max(version).over(partition),
        )

        superseded = prepared.filter(F.col(version) < F.col("_silver_latest"))

        candidates = prepared.filter(F.col(version) == F.col("_silver_latest"))
    elif september_masters and table == "caja":
        prepared = prepared.withColumn(
            "_silver_latest", F.max(batch_priority).over(partition)
        )
        candidates = prepared.filter(batch_priority == F.col("_silver_latest"))
        superseded = prepared.filter(batch_priority < F.col("_silver_latest"))
    elif september_masters and table == "horario_tienda":
        candidates, superseded = close_historical_schedules(prepared, keys)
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
