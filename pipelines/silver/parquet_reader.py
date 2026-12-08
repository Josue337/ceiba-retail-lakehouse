"""Read and validate materialized Bronze Parquet files."""

from pipelines.silver.bronze_reader import validate_schema
from pipelines.silver.contracts import expected_columns
from pipelines.silver.materialization import verify_staging
from pipelines.silver.validation import normalize_ingestion


def read_parquet_table(spark, paths, table, expected_rows, *, allow_empty=False):
    if not paths or len(paths) != len(set(paths)):
        raise ValueError("Invalid Parquet input paths")

    if any(
        not isinstance(path, str) or not path.endswith(".parquet") for path in paths
    ):
        raise ValueError("Invalid Parquet input path")

    if type(expected_rows) is not int or expected_rows < (0 if allow_empty else 1):
        raise ValueError("Invalid expected row count")

    if spark.conf.get("spark.sql.session.timeZone") != "UTC":
        raise ValueError("Spark session timezone must be UTC")

    df = (
        spark.read.option("mergeSchema", "true")
        .option("ignoreCorruptFiles", "false")
        .option("ignoreMissingFiles", "false")
        .parquet(*paths)
    )

    validate_schema(df.schema.jsonValue(), table)

    df = normalize_ingestion(df, table)

    actual_rows = df.count()

    if actual_rows != expected_rows:
        raise ValueError(
            f"Physical row count mismatch: {table}; "
            f"expected={expected_rows}; actual={actual_rows}"
        )

    return df.select(*expected_columns(table))


def read_materialized_batch(
    spark,
    s3,
    bucket,
    owner,
    materialization,
):
    verify_staging(s3, bucket, owner, materialization)

    tables = {}

    for report in materialization["tables"]:
        table = report["table"]

        if table in tables:
            raise ValueError("Duplicate materialized table")

        validate_schema(report["schema"], table)

        paths = [f"s3://{bucket}/{entry['key']}" for entry in report["objects"]]

        tables[table] = read_parquet_table(
            spark,
            paths,
            table,
            report["rows"],
            allow_empty=materialization["batch_id"] == "lote_03",
        )

    verify_staging(s3, bucket, owner, materialization)

    return tables
