"""Read historical Bronze files from an approved inventory."""

from pyspark.sql import functions as F

from pipelines.bronze.landing import load_contract
from pipelines.silver.contracts import (
    CONTRACTS,
    METADATA_COLUMNS,
    expected_columns,
)
from pipelines.silver.validation import normalize_ingestion


def read_historical_source(spark, paths, name, spec):
    if not isinstance(paths, list) or not paths:
        raise ValueError(f"Missing historical inventory: {name}")

    if any(
        not isinstance(path, str)
        or not path.endswith(".parquet")
        or any(char in path for char in "*?[]{}")
        for path in paths
    ):
        raise ValueError(f"Invalid historical path: {name}")

    if len(paths) != len(set(paths)):
        raise ValueError(f"Duplicate historical paths: {name}")

    if spark.conf.get("spark.sql.session.timeZone") != "UTC":
        raise ValueError("Spark session timezone must be UTC")

    df = (
        spark.read.option("mergeSchema", "true")
        .option("ignoreCorruptFiles", "false")
        .option("ignoreMissingFiles", "false")
        .parquet(*paths)
    )

    if name in CONTRACTS:
        df = normalize_ingestion(df, name)
        columns = expected_columns(name)
    else:
        columns = tuple(column["name"] for column in spec["columns"]) + METADATA_COLUMNS

        if tuple(df.columns) != columns:
            raise ValueError(f"Invalid catalog columns: {name}")

        for field in df.schema.fields:
            expected = "date" if field.name == "_fecha_ingesta" else "string"

            if field.dataType.simpleString() != expected:
                raise ValueError(f"Invalid catalog type: {name}.{field.name}")

        invalid_metadata = F.lit(False)

        for column in METADATA_COLUMNS:
            invalid_metadata = invalid_metadata | F.col(column).isNull()

        invalid_metadata = (
            invalid_metadata
            | ~F.col("_hash_registro").rlike(r"^[0-9a-f]{64}$")
            | (F.length(F.trim(F.col("_origen"))) == 0)
        )

        if df.filter(invalid_metadata).limit(1).count():
            raise ValueError(f"Invalid catalog metadata: {name}")

    invalid_provenance = df.filter(
        (F.col("_lote") != spec["batch_id"])
        | (F.col("_fuente") != name)
        | (F.col("_origen") != spec["origin"])
    )

    if invalid_provenance.limit(1).count():
        raise ValueError(f"Invalid historical provenance: {name}")

    actual_rows = df.count()

    if actual_rows != spec["expected_records"]:
        raise ValueError(
            f"Historical row count mismatch: {name}; "
            f"expected={spec['expected_records']}; "
            f"actual={actual_rows}"
        )

    return df.select(*columns)


def read_historical(spark, inventory):
    """Read all 17 historical sources from explicit paths."""
    contract, _ = load_contract()

    sources = contract["sources"]

    if set(inventory) != set(sources):
        raise ValueError("Incomplete historical inventory")

    operational = {}
    catalogs = {}

    for name, spec in sorted(sources.items()):
        df = read_historical_source(
            spark,
            inventory[name],
            name,
            spec,
        )

        if name in CONTRACTS:
            operational[name] = df
        else:
            catalogs[name] = df

    return {
        "operational": operational,
        "catalogs": catalogs,
    }
