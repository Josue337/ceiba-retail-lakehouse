"""Materialize natural-key Gold datasets as immutable, verified Parquet."""

import hashlib
import re
from base64 import b64encode
from tempfile import TemporaryFile

from pipelines.bronze.incremental_manifest import validate_version_id
from pipelines.common.publication_identity import require_hex
from pipelines.gold.loader import TABLE_COLUMNS, TOTAL_COLUMNS
from pipelines.silver.materialization import (
    MAX_COPY_BYTES,
    require_empty_prefix,
    verify_staging,
)
from pipelines.silver.s3_outputs import inventory_objects

PHYSICAL_VERSION = "2.0.0"


def fields(schema):
    return [(field["name"], field["type"]) for field in schema["fields"]]


def run_prefix(execution):
    return f"gold/runs/execution_id={require_hex(execution, 32, 'Gold execution')}/"


def require_columns(table, schema):
    columns = dict(fields(schema))
    if (
        tuple(columns) != TABLE_COLUMNS[table]
        or len(schema["fields"]) != len(columns)
        or any(
            not re.fullmatch(
                r"decimal\(\d+,[0-{}]\)".format(3 if column == "cantidad" else 2),
                columns[column],
            )
            for column in TOTAL_COLUMNS.get(table, ())
        )
    ):
        raise ValueError(f"Invalid Gold Parquet schema: {table}")


def verify_physical(s3, config, body):
    prefix = run_prefix(body["execution_id"]) + "data/"
    silver = body["silver_reference"]
    if (
        body["schema_version"] != PHYSICAL_VERSION
        or silver
        != {
            f"manifest_{field}": body["identity"]["input_manifest"][field]
            for field in ("key", "version_id", "sha256")
        }
        or body["equivalence"] != "business_keys"
    ):
        raise ValueError("Invalid Gold physical publication")

    seen = set()
    for report in body["tables"]:
        table = report["table"]
        if (
            table not in TABLE_COLUMNS
            or table in seen
            or type(report["rows"]) is not int
            or report["rows"] < 0
            or body["row_counts"].get(table) != report["rows"]
            or report["silver_reference"] != silver
            or report["fingerprint"] != body["fingerprint"]
            or report["generation"] != body["generation"]
            or not report["objects"]
        ):
            raise ValueError("Invalid Gold table inventory")
        seen.add(table)
        require_columns(table, report["schema"])
        for entry in report["objects"]:
            if (
                not re.fullmatch(
                    re.escape(f"{prefix}{table}/") + r"part-[0-9]{8}\.parquet",
                    entry["key"],
                )
                or type(entry["size_bytes"]) is not int
                or not 0 < entry["size_bytes"] <= MAX_COPY_BYTES
                or not re.fullmatch(r'"[a-f0-9]{32}"', entry["etag"])
            ):
                raise ValueError("Invalid Gold Parquet object")
            validate_version_id(entry["version_id"])
    if seen != set(TABLE_COLUMNS) or seen != set(body["row_counts"]):
        raise ValueError("Incomplete Gold table inventory")
    verify_staging(
        s3,
        config.bucket,
        config.bucket_owner,
        {
            "prefix": prefix,
            "tables": body["tables"],
        },
    )


def promote_object(s3, config, source, key):
    """Stream an exact Spark output through a bounded driver disk buffer."""
    common = {"Bucket": config.bucket, "ExpectedBucketOwner": config.bucket_owner}
    if source["size_bytes"] > MAX_COPY_BYTES:
        raise ValueError("Gold Parquet part exceeds the create-only PUT limit")
    response = s3.get_object(
        **common,
        Key=source["key"],
        VersionId=source["version_id"],
        IfMatch=source["etag"],
    )
    stream = response["Body"]
    digest = hashlib.sha256()
    with TemporaryFile() as file:
        try:
            if (
                response["VersionId"] != source["version_id"]
                or response["ContentLength"] != source["size_bytes"]
                or response["ServerSideEncryption"] != "AES256"
            ):
                raise ValueError("Gold staging object changed")
            for chunk in stream.iter_chunks(chunk_size=1024 * 1024):
                file.write(chunk)
                digest.update(chunk)
        finally:
            stream.close()
        if file.tell() != source["size_bytes"]:
            raise ValueError("Incomplete Gold staging object")
        file.seek(0)
        result = s3.put_object(
            **common,
            Key=key,
            Body=file,
            ContentLength=source["size_bytes"],
            ChecksumSHA256=b64encode(digest.digest()).decode("ascii"),
            IfNoneMatch="*",
            ServerSideEncryption="AES256",
        )
    entry = {
        "key": key,
        "etag": result["ETag"],
        "version_id": result["VersionId"],
        "size_bytes": source["size_bytes"],
    }
    validate_version_id(entry["version_id"])
    return entry


def materialize(spark, s3, config, gold, binding, renew, *, uri=None):
    """Return the re-read frames and inventory consumed by the DW publisher."""
    from pipelines.gold.differential import snapshot_tables

    tables = snapshot_tables(gold)
    if uri is None:

        def uri(key):
            return f"s3://{config.bucket}/{key}"

    prefix = run_prefix(config.execution_id) + "data/"
    staging = f"artifacts/temp/gold/output/execution_id={config.execution_id}/"
    require_empty_prefix(s3, config.bucket, config.bucket_owner, prefix)
    require_empty_prefix(s3, config.bucket, config.bucket_owner, staging)
    reports = []
    result = {"dimensions": {}, "facts": {}}
    for table, columns in TABLE_COLUMNS.items():
        renew()
        source = tables[table].select(*columns).persist()
        try:
            schema = source.schema.jsonValue()
            require_columns(table, schema)
            destination = f"{staging}{table}/"
            source.write.mode("errorifexists").option("compression", "snappy").option(
                "maxRecordsPerFile", 250_000
            ).parquet(uri(destination))
            staged = inventory_objects(s3, config, destination)
            objects = [
                promote_object(
                    s3, config, entry, f"{prefix}{table}/part-{index:08d}.parquet"
                )
                for index, entry in enumerate(staged)
            ]
            actual = spark.read.parquet(*[uri(entry["key"]) for entry in objects])
            count = source.count()
            # Equal cardinality and one directional multiset difference imply equality.
            if (
                fields(actual.schema.jsonValue()) != fields(schema)
                or actual.count() != count
                or source.exceptAll(actual).limit(1).count()
            ):
                raise ValueError(f"Gold Parquet content mismatch: {table}")
            reports.append(
                {
                    "table": table,
                    "schema": schema,
                    "rows": count,
                    "objects": objects,
                    **binding,
                }
            )
            result["dimensions" if table.startswith("dim_") else "facts"][table] = (
                actual
            )
        finally:
            source.unpersist()
    verify_staging(
        s3,
        config.bucket,
        config.bucket_owner,
        {
            "prefix": prefix,
            "tables": reports,
        },
    )
    return result, reports
