"""Write and verify a distributed inventory under an isolated Silver run prefix."""

import re

from pipelines.bronze.incremental_manifest import validate_version_id
from pipelines.silver.execution import INVENTORY
from pipelines.silver.materialization import require_empty_prefix, verify_staged_object


def inventory_objects(s3, config, prefix):
    result = []
    paginator = s3.get_paginator("list_objects_v2")
    for page in paginator.paginate(
        Bucket=config.bucket,
        Prefix=prefix,
        ExpectedBucketOwner=config.bucket_owner,
    ):
        for record in page.get("Contents", []):
            key = record["Key"]
            if key == f"{prefix}_SUCCESS":
                continue
            if not re.fullmatch(r"[A-Za-z0-9_.-]+\.parquet", key[len(prefix) :]):
                raise ValueError("Unexpected Silver output object")
            head = s3.head_object(
                Bucket=config.bucket,
                Key=key,
                ExpectedBucketOwner=config.bucket_owner,
            )
            version = head.get("VersionId")
            validate_version_id(version)
            if (
                head.get("ETag") != record["ETag"]
                or head.get("ContentLength") != record["Size"]
                or head.get("ServerSideEncryption") != "AES256"
                or record["Size"] <= 0
            ):
                raise ValueError("Unstable Silver output object")
            entry = {
                "key": key,
                "version_id": version,
                "size_bytes": record["Size"],
                "etag": record["ETag"],
            }
            verify_staged_object(s3, config.bucket, config.bucket_owner, entry)
            result.append(entry)
    if not result or len({entry["key"] for entry in result}) != len(result):
        raise ValueError("Empty or ambiguous Silver Parquet inventory")
    return sorted(result, key=lambda entry: entry["key"])


def write_s3_outputs(spark, s3, config, outputs, renew):
    require_empty_prefix(s3, config.bucket, config.bucket_owner, config.output_prefix)
    reports = []
    for group, expected in INVENTORY.items():
        if set(outputs[group]) != expected:
            raise ValueError("Incomplete Silver table inventory")
        for table, frame in sorted(outputs[group].items()):
            renew()
            prefix = f"{config.output_prefix}{group}/{table}/"
            frame.write.mode("errorifexists").parquet(f"s3://{config.bucket}/{prefix}")
            objects = inventory_objects(s3, config, prefix)
            actual = spark.read.parquet(
                *[f"s3://{config.bucket}/{entry['key']}" for entry in objects],
            )
            rows = frame.count()
            if (
                actual.schema.simpleString() != frame.schema.simpleString()
                or actual.count() != rows
                or actual.exceptAll(frame).limit(1).count()
                or frame.exceptAll(actual).limit(1).count()
            ):
                raise ValueError(f"Silver output verification failed: {table}")
            if inventory_objects(s3, config, prefix) != objects:
                raise ValueError(f"Silver output inventory changed: {table}")
            reports.append(
                {
                    "group": group,
                    "table": table,
                    "schema": frame.schema.jsonValue(),
                    "rows": rows,
                    "objects": objects,
                }
            )
    return reports
