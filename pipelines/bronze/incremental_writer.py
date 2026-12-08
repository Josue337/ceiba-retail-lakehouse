"""Write and verify incremental Bronze Parquet outputs."""

import re

from pipelines.bronze.incremental_manifest import batch_number
from pipelines.ingestion.september_contract import SEPTEMBER, SEPTEMBER_TABLES

EXPECTED_TABLES = frozenset(
    {
        "cliente",
        "factura",
        "detalle_factura",
        "pago_factura",
    }
)


def output_prefix(batch_id, owner_token, table, *, allow_september=False):
    """Build an isolated output prefix for one execution."""
    number = batch_number(batch_id, allow_september=allow_september)

    if table not in batch_tables(batch_id):
        raise ValueError("Unexpected Bronze table")

    if not isinstance(owner_token, str) or not re.fullmatch(
        r"[a-f0-9]{32}", owner_token
    ):
        raise ValueError("Invalid execution identifier")

    return f"bronze/incremental/lote={number}/runs/{owner_token}/fuente={table}/"


def batch_tables(batch_id):
    return SEPTEMBER_TABLES if batch_id == SEPTEMBER else EXPECTED_TABLES


def parquet_inventory(s3, bucket, owner, prefix):
    """Collect the exact Parquet objects written by Spark."""
    paginator = s3.get_paginator("list_objects_v2")
    objects = []

    for page in paginator.paginate(
        Bucket=bucket,
        Prefix=prefix,
        ExpectedBucketOwner=owner,
    ):
        for entry in page.get("Contents", []):
            key = entry["Key"]

            if not key.endswith(".parquet"):
                continue

            response = s3.head_object(
                Bucket=bucket,
                Key=key,
                ExpectedBucketOwner=owner,
            )

            version = response.get("VersionId")
            size = response.get("ContentLength")
            etag = response.get("ETag")

            if not version or version == "null":
                raise ValueError("Missing Parquet object version")

            if response.get("ServerSideEncryption") != "AES256":
                raise ValueError("Unexpected Parquet encryption")

            if type(size) is not int or size <= 0:
                raise ValueError("Invalid Parquet object size")

            if size != entry["Size"]:
                raise ValueError("Parquet object size changed")

            if not etag or etag != entry.get("ETag"):
                raise ValueError("Parquet object identity changed")

            objects.append(
                {
                    "key": key,
                    "version_id": version,
                    "size_bytes": size,
                    "etag": etag,
                }
            )

    if not objects:
        raise ValueError("No Parquet objects found")

    return sorted(objects, key=lambda item: item["key"])


def write_table(
    spark,
    s3,
    bucket,
    owner,
    batch_id,
    owner_token,
    table,
    dataframe,
    expected_count,
):
    """Write one table and reconcile its physical output."""
    prefix = output_prefix(batch_id, owner_token, table, allow_september=True)
    uri = f"s3://{bucket}/{prefix}"

    existing = s3.list_objects_v2(
        Bucket=bucket,
        Prefix=prefix,
        MaxKeys=1,
        ExpectedBucketOwner=owner,
    )

    if existing.get("Contents"):
        raise ValueError("Bronze execution output already exists")

    data = dataframe.cache()

    try:
        input_count = data.count()

        if input_count != expected_count:
            raise ValueError(f"Bronze input count mismatch: {table}")

        data.write.mode("errorifexists").parquet(uri)

        before = parquet_inventory(s3, bucket, owner, prefix)

        paths = [f"s3://{bucket}/{item['key']}" for item in before]

        written = spark.read.parquet(*paths)

        if written.schema.simpleString() != data.schema.simpleString():
            raise ValueError(f"Bronze schema mismatch: {table}")

        output_count = written.count()

        if output_count != expected_count:
            raise ValueError(f"Bronze output count mismatch: {table}")

        if (
            data.exceptAll(written).limit(1).count()
            or written.exceptAll(data).limit(1).count()
        ):
            raise ValueError(f"Bronze content mismatch: {table}")

        after = parquet_inventory(s3, bucket, owner, prefix)

        if before != after:
            raise ValueError("Parquet inventory changed during verification")

        return {
            "table": table,
            "rows": output_count,
            "parquet_uri": uri,
            "schema": written.schema.jsonValue(),
            "objects": after,
        }

    finally:
        data.unpersist()


def write_batch(
    spark,
    s3,
    bucket,
    owner,
    batch_id,
    owner_token,
    tables,
    expected_counts,
    before_table,
):
    """Write exactly the tables declared for this verified batch."""
    batch_number(batch_id, allow_september=True)
    expected_tables = batch_tables(batch_id)

    if set(tables) != expected_tables:
        raise ValueError("Unexpected Bronze table inventory")

    if set(expected_counts) != expected_tables:
        raise ValueError("Unexpected Bronze count inventory")

    reports = []

    for table in sorted(expected_tables):
        before_table()

        report = write_table(
            spark,
            s3,
            bucket,
            owner,
            batch_id,
            owner_token,
            table,
            tables[table],
            expected_counts[table],
        )

        reports.append(report)

    return reports
