"""Tests for verified Bronze publications."""

from copy import deepcopy
from io import BytesIO
from unittest.mock import Mock

import pytest

from pipelines.bronze.incremental_writer import output_prefix
from pipelines.ingestion.incremental_source import canonical_json, digest
from pipelines.silver.bronze_reader import (
    expected_counts,
    read_bronze_publication,
)
from pipelines.silver.contracts import CONTRACTS, METADATA_COLUMNS

BUCKET = "ceiba-test-bucket"
OWNER = "123456789012"
EXECUTION = "a" * 32


def schema_for(table):
    aliases = {
        "smallint": "short",
        "bigint": "long",
        "int": "integer",
        "tinyint": "byte",
    }

    fields = [
        {
            "name": field["name"],
            "type": aliases.get(field["spark_type"], field["spark_type"]),
            "nullable": True,
            "metadata": {},
        }
        for field in CONTRACTS[table]["fields"]
    ]

    fields.extend(
        {
            "name": name,
            "type": ("timestamp" if name == "_fecha_ingesta" else "string"),
            "nullable": True,
            "metadata": {},
        }
        for name in METADATA_COLUMNS
    )

    return {"type": "struct", "fields": fields}


def publication(batch="lote_01"):
    number = batch.removeprefix("lote_")
    counts = expected_counts(batch)

    control = {
        "batch_id": batch,
        "stage": "bronze",
        "status": "PUBLISHED",
        "destination_bucket": BUCKET,
        "destination_owner": OWNER,
        "batch_sha256": "b" * 64,
        "landing_manifest_key": (
            f"artifacts/manifests/incremental/lote={number}/_published.json"
        ),
        "landing_manifest_version_id": "landing-v1",
        "landing_manifest_sha256": "c" * 64,
        "manifest_key": (
            f"bronze/incremental/lote={number}/runs/{EXECUTION}/_published.json"
        ),
        "manifest_version_id": "bronze-v1",
    }

    reports = []

    for table, rows in sorted(counts.items()):
        prefix = output_prefix(batch, EXECUTION, table)

        reports.append(
            {
                "table": table,
                "rows": rows,
                "parquet_uri": f"s3://{BUCKET}/{prefix}",
                "schema": schema_for(table),
                "objects": [
                    {
                        "key": prefix + "part-00000.parquet",
                        "version_id": "parquet-v1",
                        "size_bytes": 1024,
                        "etag": '"test-etag"',
                    }
                ],
            }
        )

    manifest = {
        "schema_version": "1.0.0",
        "batch_id": batch,
        "stage": "bronze",
        "status": "PUBLISHED",
        "batch_sha256": control["batch_sha256"],
        "landing_manifest_key": control["landing_manifest_key"],
        "landing_manifest_version_id": control["landing_manifest_version_id"],
        "landing_manifest_sha256": control["landing_manifest_sha256"],
        "ingested_at": "2026-12-01T20:00:00+00:00",
        "execution_id": EXECUTION,
        "tables": reports,
        "total_rows": sum(counts.values()),
    }

    return control, manifest


def clients(control, manifest):
    body = canonical_json(manifest)
    control["manifest_sha256"] = digest(body)

    table = Mock()
    table.get_item.return_value = {"Item": deepcopy(control)}

    s3 = Mock()
    s3.get_bucket_versioning.return_value = {"Status": "Enabled"}

    s3.get_object.return_value = {
        "Body": BytesIO(body),
        "VersionId": control["manifest_version_id"],
        "ContentLength": len(body),
        "ServerSideEncryption": "AES256",
    }

    objects = {
        entry["key"]: entry
        for report in manifest["tables"]
        for entry in report["objects"]
    }

    def head_object(**kwargs):
        entry = objects[kwargs["Key"]]
        return {
            "VersionId": entry["version_id"],
            "ContentLength": entry["size_bytes"],
            "ETag": entry["etag"],
            "ServerSideEncryption": "AES256",
        }

    def paginate(**kwargs):
        return [
            {
                "Contents": [
                    {
                        "Key": key,
                        "Size": entry["size_bytes"],
                        "ETag": entry["etag"],
                    }
                    for key, entry in objects.items()
                    if key.startswith(kwargs["Prefix"])
                ]
            }
        ]

    s3.head_object.side_effect = head_object
    s3.get_paginator.return_value.paginate.side_effect = paginate

    return s3, table


def read(s3, table, batch="lote_01"):
    return read_bronze_publication(s3, table, batch, BUCKET, OWNER)


@pytest.mark.parametrize(
    "batch,total",
    [
        ("lote_01", 236279),
        ("lote_02", 235312),
    ],
)
def test_valid_publication(batch, total):
    control, manifest = publication(batch)
    s3, table = clients(control, manifest)

    result = read(s3, table, batch)

    assert result["manifest"] == manifest
    assert result["manifest"]["total_rows"] == total

    table.get_item.assert_called_once_with(
        Key={"batch_id": batch, "stage": "bronze"},
        ConsistentRead=True,
    )

    s3.get_object.assert_called_once_with(
        Bucket=BUCKET,
        Key=control["manifest_key"],
        VersionId=control["manifest_version_id"],
        ExpectedBucketOwner=OWNER,
    )

    for report in manifest["tables"]:
        for entry in report["objects"]:
            s3.head_object.assert_any_call(
                Bucket=BUCKET,
                Key=entry["key"],
                VersionId=entry["version_id"],
                ExpectedBucketOwner=OWNER,
            )


@pytest.mark.parametrize(
    "status",
    ["IN_PROGRESS", "FAILED_RETRYABLE", "BLOCKED"],
)
def test_reject_unpublished_control(status):
    control, manifest = publication()
    control["status"] = status
    s3, table = clients(control, manifest)

    with pytest.raises(ValueError, match="status"):
        read(s3, table)

    s3.get_object.assert_not_called()


def test_reject_missing_control():
    control, manifest = publication()
    s3, table = clients(control, manifest)
    table.get_item.return_value = {}

    with pytest.raises(ValueError, match="not found"):
        read(s3, table)

    s3.get_object.assert_not_called()


@pytest.mark.parametrize(
    "field,value",
    [
        ("stage", "landing"),
        ("destination_bucket", "other-bucket"),
        ("destination_owner", "999999999999"),
        ("manifest_version_id", "null"),
        ("manifest_sha256", "invalid"),
        ("manifest_key", "unexpected.json"),
    ],
)
def test_reject_invalid_control(field, value):
    control, manifest = publication()
    s3, table = clients(control, manifest)
    table.get_item.return_value["Item"][field] = value

    with pytest.raises(ValueError):
        read(s3, table)

    s3.get_object.assert_not_called()


def test_reject_altered_manifest():
    control, manifest = publication()
    s3, table = clients(control, manifest)

    body = canonical_json(manifest)
    altered = body.replace(b"PUBLISHED", b"CORRUPTED")

    assert altered != body

    s3.get_object.return_value["Body"] = BytesIO(altered)
    s3.get_object.return_value["ContentLength"] = len(altered)

    with pytest.raises(ValueError, match="checksum"):
        read(s3, table)


def test_reject_wrong_manifest_version():
    control, manifest = publication()
    s3, table = clients(control, manifest)
    s3.get_object.return_value["VersionId"] = "wrong-version"

    with pytest.raises(ValueError, match="version"):
        read(s3, table)


@pytest.mark.parametrize(
    "field,value",
    [
        ("batch_id", "lote_02"),
        ("stage", "landing"),
        ("status", "IN_PROGRESS"),
        ("schema_version", "2.0.0"),
        ("execution_id", "d" * 32),
        ("total_rows", 1),
        ("batch_sha256", "e" * 64),
        ("landing_manifest_version_id", "wrong-version"),
    ],
)
def test_reject_manifest_identity(field, value):
    control, manifest = publication()
    manifest[field] = value
    s3, table = clients(control, manifest)

    with pytest.raises(ValueError):
        read(s3, table)


def test_reject_missing_table():
    control, manifest = publication()
    manifest["tables"].pop()
    s3, table = clients(control, manifest)

    with pytest.raises(ValueError, match="inventory"):
        read(s3, table)


def test_reject_duplicate_table():
    control, manifest = publication()
    manifest["tables"][1] = deepcopy(manifest["tables"][0])
    s3, table = clients(control, manifest)

    with pytest.raises(ValueError, match="table"):
        read(s3, table)


def test_reject_wrong_table_count():
    control, manifest = publication()
    manifest["tables"][0]["rows"] += 1
    s3, table = clients(control, manifest)

    with pytest.raises(ValueError, match="count"):
        read(s3, table)


def test_reject_wrong_schema():
    control, manifest = publication()
    manifest["tables"][0]["schema"]["fields"][0]["type"] = "boolean"
    s3, table = clients(control, manifest)

    with pytest.raises(ValueError, match="schema"):
        read(s3, table)


def test_reject_empty_inventory():
    control, manifest = publication()
    manifest["tables"][0]["objects"] = []
    s3, table = clients(control, manifest)

    with pytest.raises(ValueError, match="inventory"):
        read(s3, table)


def test_reject_wrong_parquet_version():
    control, manifest = publication()
    s3, table = clients(control, manifest)
    original = s3.head_object.side_effect

    def wrong_version(**kwargs):
        result = original(**kwargs)
        result["VersionId"] = "wrong-version"
        return result

    s3.head_object.side_effect = wrong_version

    with pytest.raises(ValueError, match="version"):
        read(s3, table)


def test_reject_changed_latest_version():
    control, manifest = publication()
    s3, table = clients(control, manifest)
    original = s3.head_object.side_effect

    def changed_version(**kwargs):
        result = original(**kwargs)

        if "VersionId" not in kwargs:
            result["VersionId"] = "new-version"

        return result

    s3.head_object.side_effect = changed_version

    with pytest.raises(ValueError, match="inventory"):
        read(s3, table)


def test_reject_missing_physical_object():
    control, manifest = publication()
    s3, table = clients(control, manifest)

    paginator = s3.get_paginator.return_value
    paginator.paginate.side_effect = None
    paginator.paginate.return_value = [{"Contents": []}]

    with pytest.raises(ValueError, match="Parquet"):
        read(s3, table)


def test_reject_disabled_versioning():
    control, manifest = publication()
    s3, table = clients(control, manifest)

    s3.get_bucket_versioning.return_value = {"Status": "Suspended"}

    with pytest.raises(ValueError, match="versioning"):
        read(s3, table)

    s3.get_object.assert_not_called()


def test_reject_reserved_batch():
    s3 = Mock()
    table = Mock()

    with pytest.raises(ValueError, match="batch"):
        read(s3, table, "lote_03")

    table.get_item.assert_not_called()
    s3.get_object.assert_not_called()
