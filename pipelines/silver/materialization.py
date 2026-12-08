"""Materialize exact Bronze object versions for Silver processing."""

import re
from uuid import uuid4

from pipelines.bronze.incremental_manifest import (
    batch_number,
    validate_version_id,
)
from pipelines.silver.bronze_reader import (
    read_bronze_publication,
)

MAX_COPY_BYTES = 5_000_000_000


def staging_prefix(batch_id, execution_id, *, allow_september=False):
    number = batch_number(batch_id, allow_september=allow_september)

    if not isinstance(execution_id, str) or not re.fullmatch(
        r"[0-9a-f]{32}", execution_id
    ):
        raise ValueError("Invalid Silver execution identity")

    return f"silver/_staging/execution_id={execution_id}/lote={number}/"


def require_empty_prefix(s3, bucket, owner, prefix):
    response = s3.list_objects_v2(
        Bucket=bucket,
        Prefix=prefix,
        MaxKeys=1,
        ExpectedBucketOwner=owner,
    )

    if response.get("Contents") or response.get("KeyCount", 0):
        raise ValueError("Silver staging prefix already exists")


def copy_exact_object(s3, bucket, owner, source, destination):
    version = source["version_id"]
    size = source["size_bytes"]

    validate_version_id(version)

    if type(size) is not int or not 0 < size <= MAX_COPY_BYTES:
        raise ValueError("Unsupported Parquet copy size")

    response = s3.copy_object(
        Bucket=bucket,
        Key=destination,
        CopySource={
            "Bucket": bucket,
            "Key": source["key"],
            "VersionId": version,
        },
        CopySourceIfMatch=source["etag"],
        ExpectedBucketOwner=owner,
        ExpectedSourceBucketOwner=owner,
        ServerSideEncryption="AES256",
        MetadataDirective="COPY",
    )

    if response.get("CopySourceVersionId") != version:
        raise ValueError("Copied source version mismatch")

    destination_version = response.get("VersionId")
    validate_version_id(destination_version)

    result = response.get("CopyObjectResult", {})
    etag = result.get("ETag")

    if not isinstance(etag, str) or not etag:
        raise ValueError("Missing destination ETag")

    copied = {
        "key": destination,
        "version_id": destination_version,
        "size_bytes": size,
        "etag": etag,
        "source_key": source["key"],
        "source_version_id": version,
        "source_etag": source["etag"],
    }

    verify_staged_object(s3, bucket, owner, copied)

    return copied


def verify_staged_object(s3, bucket, owner, entry):
    expected = {
        "VersionId": entry["version_id"],
        "ContentLength": entry["size_bytes"],
        "ETag": entry["etag"],
        "ServerSideEncryption": "AES256",
    }

    for version_args in (
        {"VersionId": entry["version_id"]},
        {},
    ):
        response = s3.head_object(
            Bucket=bucket,
            Key=entry["key"],
            ExpectedBucketOwner=owner,
            **version_args,
        )

        if any(response.get(field) != value for field, value in expected.items()):
            raise ValueError("Silver staged object mismatch")


def verify_staging(s3, bucket, owner, materialization):
    expected = {}

    for report in materialization["tables"]:
        for entry in report["objects"]:
            if entry["key"] in expected:
                raise ValueError("Duplicate staged object")

            expected[entry["key"]] = entry
            verify_staged_object(s3, bucket, owner, entry)

    actual = {}
    paginator = s3.get_paginator("list_objects_v2")

    for page in paginator.paginate(
        Bucket=bucket,
        Prefix=materialization["prefix"],
        ExpectedBucketOwner=owner,
    ):
        for entry in page.get("Contents", []):
            key = entry["Key"]

            if key in actual:
                raise ValueError("Duplicate staging inventory key")

            actual[key] = {
                "size_bytes": entry["Size"],
                "etag": entry["ETag"],
            }

    expected_inventory = {
        key: {
            "size_bytes": entry["size_bytes"],
            "etag": entry["etag"],
        }
        for key, entry in expected.items()
    }

    if actual != expected_inventory:
        raise ValueError("Silver staging inventory mismatch")


def materialize_batch(
    s3,
    control_table,
    batch_id,
    bucket,
    owner,
    execution_id=None,
    expected_reference=None,
    *,
    september_approval_sha256=None,
):
    if execution_id is None:
        execution_id = uuid4().hex

    prefix = staging_prefix(
        batch_id, execution_id, allow_september=september_approval_sha256 is not None
    )

    if expected_reference is None:
        publication = read_bronze_publication(
            s3, control_table, batch_id, bucket, owner
        )
    else:
        options = {}
        if september_approval_sha256 is not None:
            options["september_approval_sha256"] = september_approval_sha256
        publication = read_bronze_publication(
            s3,
            control_table,
            batch_id,
            bucket,
            owner,
            expected_reference=expected_reference,
            **options,
        )

    require_empty_prefix(s3, bucket, owner, prefix)

    manifest = publication["manifest"]

    for report in manifest["tables"]:
        for source in report["objects"]:
            size = source["size_bytes"]

            if type(size) is not int or not 0 < size <= MAX_COPY_BYTES:
                raise ValueError("Unsupported Parquet copy size")

    reports = []

    for report in manifest["tables"]:
        table = report["table"]
        objects = []

        for index, source in enumerate(report["objects"]):
            destination = f"{prefix}fuente={table}/part-{index:08d}.parquet"

            objects.append(
                copy_exact_object(
                    s3,
                    bucket,
                    owner,
                    source,
                    destination,
                )
            )

        reports.append(
            {
                "table": table,
                "rows": report["rows"],
                "schema": report["schema"],
                "objects": objects,
            }
        )

    result = {
        "execution_id": execution_id,
        "batch_id": batch_id,
        "prefix": prefix,
        "source_manifest_key": publication["control"]["manifest_key"],
        "source_manifest_version_id": publication["control"]["manifest_version_id"],
        "source_manifest_sha256": publication["control"]["manifest_sha256"],
        "total_rows": manifest["total_rows"],
        "total_bytes": sum(
            entry["size_bytes"] for report in reports for entry in report["objects"]
        ),
        "tables": reports,
    }

    verify_staging(s3, bucket, owner, result)

    return result
