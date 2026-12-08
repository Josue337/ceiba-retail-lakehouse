"""Structural validation for operational Silver inputs."""

from pyspark.sql import functions as F

from pipelines.silver.contracts import (
    BRONZE_BATCH_PRIORITY,
    CONTRACTS,
    INCREMENTAL_TABLES_BY_BATCH,
    METADATA_COLUMNS,
    expected_columns,
    required_columns,
)


def validate_structure(df, table, *, source_batch=None):
    """Reject invalid schemas and records before consolidation."""
    columns = expected_columns(table)

    if len(df.columns) != len(columns) or set(df.columns) != set(columns):
        raise ValueError(f"Unexpected Silver columns: {table}")

    actual_types = {
        field.name: field.dataType.simpleString() for field in df.schema.fields
    }

    for field in CONTRACTS[table]["fields"]:
        name = field["name"]
        expected = field["spark_type"]

        if actual_types[name] != expected:
            raise ValueError(f"Unexpected Silver type: {table}.{name}")

    for name in METADATA_COLUMNS:
        allowed = {"date", "timestamp"} if name == "_fecha_ingesta" else {"string"}

        if actual_types[name] not in allowed:
            raise ValueError(f"Unexpected Silver metadata type: {table}.{name}")

    checks = {}

    for name in required_columns(table) + METADATA_COLUMNS:
        checks[f"null_{name}"] = F.col(name).isNull()

    for name in required_columns(table):
        if actual_types[name] == "string":
            checks[f"empty_{name}"] = F.length(F.trim(F.col(name))) == 0

    allowed_batches = (
        "historical",
        *(
            batch
            for batch in BRONZE_BATCH_PRIORITY
            if table in INCREMENTAL_TABLES_BY_BATCH.get(batch, ())
        ),
    )

    if source_batch is not None:
        if source_batch not in allowed_batches:
            raise ValueError(f"Unexpected batch for Silver source: {table}")
        allowed_batches = (source_batch,)
    checks["invalid_batch"] = ~F.col("_lote").isin(*allowed_batches)

    checks["invalid_source"] = F.col("_fuente") != table

    checks["invalid_origin"] = F.length(F.trim(F.col("_origen"))) == 0

    checks["invalid_hash"] = ~F.col("_hash_registro").rlike(r"^[0-9a-f]{64}$")

    summary = df.agg(
        *[
            F.count(F.when(condition, F.lit(1))).alias(name)
            for name, condition in checks.items()
        ]
    ).first()

    violations = {name: count for name, count in summary.asDict().items() if count}

    if violations:
        raise ValueError(f"Invalid Silver records: {table}: {violations}")

    return df.select(*columns)


def normalize_ingestion(df, table, *, source_batch=None):
    """Normalize Bronze ingestion metadata to a UTC timestamp."""
    timezone = df.sparkSession.conf.get("spark.sql.session.timeZone")

    if timezone != "UTC":
        raise ValueError("Silver requires Spark session timezone UTC")

    validated = validate_structure(df, table, source_batch=source_batch)

    return validated.withColumn(
        "_fecha_ingesta",
        F.col("_fecha_ingesta").cast("timestamp"),
    )
