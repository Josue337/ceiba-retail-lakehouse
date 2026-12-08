"""Read and verify incremental Bronze publications."""

import re

from pipelines.bronze.incremental_manifest import (
    batch_number,
    expected_bronze_counts,
    expected_manifest_key,
    load_contract,
    load_september_contract,
    parse_manifest,
    require_fields,
    validate_manifest,
    validate_sha256,
    validate_version_id,
)
from pipelines.bronze.incremental_reader import (
    MAX_MANIFEST_BYTES,
    read_versioned_object,
)
from pipelines.bronze.incremental_writer import (
    output_prefix,
    parquet_inventory,
)
from pipelines.ingestion.september_contract import SEPTEMBER, SEPTEMBER_VERSION
from pipelines.silver.contracts import (
    CONTRACTS,
    METADATA_COLUMNS,
    expected_columns,
)

MANIFEST_FIELDS = {
    "schema_version",
    "batch_id",
    "batch_sha256",
    "landing_manifest_key",
    "landing_manifest_version_id",
    "landing_manifest_sha256",
    "stage",
    "status",
    "ingested_at",
    "execution_id",
    "tables",
    "total_rows",
}

REPORT_FIELDS = {
    "table",
    "rows",
    "parquet_uri",
    "schema",
    "objects",
}

OBJECT_FIELDS = {
    "key",
    "version_id",
    "size_bytes",
    "etag",
}


def expected_counts(batch_id):
    """Derive expected Bronze counts from the official contract."""
    batch_number(batch_id)
    contract, _ = load_contract()
    counts = {}

    for spec in contract["batches"][batch_id]["files"].values():
        counts[spec["table"]] = spec["records"]

        for child in spec.get("children", {}).values():
            counts[child["table"]] = child["records"]

    return counts


def read_bronze_control(table, batch_id, bucket, owner):
    """Read the published Bronze control item consistently."""
    number = batch_number(batch_id, allow_september=True)

    if not re.fullmatch(r"[0-9]{12}", owner):
        raise ValueError("Invalid destination owner")

    item = table.get_item(
        Key={"batch_id": batch_id, "stage": "bronze"},
        ConsistentRead=True,
    ).get("Item")

    if not isinstance(item, dict):
        raise ValueError("Bronze control item not found")

    expected = {
        "batch_id": batch_id,
        "stage": "bronze",
        "status": "PUBLISHED",
        "destination_bucket": bucket,
        "destination_owner": owner,
        "landing_manifest_key": expected_manifest_key(number, allow_september=True),
    }

    for field, value in expected.items():
        if item.get(field) != value:
            raise ValueError(f"Bronze control mismatch: {field}")

    for field in (
        "batch_sha256",
        "manifest_sha256",
        "landing_manifest_sha256",
    ):
        validate_sha256(item.get(field))

    for field in (
        "manifest_version_id",
        "landing_manifest_version_id",
    ):
        validate_version_id(item.get(field))

    key = item.get("manifest_key")
    pattern = (
        rf"bronze/incremental/lote={number}/runs/"
        r"[0-9a-f]{32}/_published\.json"
    )

    if not isinstance(key, str) or not re.fullmatch(pattern, key):
        raise ValueError("Unexpected Bronze manifest key")

    return item


def validate_schema(schema, table):
    """Check the declared Parquet schema against Bronze."""
    require_fields(schema, {"type", "fields"})

    if schema["type"] != "struct":
        raise ValueError("Invalid Bronze schema")

    fields = schema["fields"]

    if not isinstance(fields, list):
        raise ValueError("Invalid Bronze schema fields")

    for field in fields:
        require_fields(
            field,
            {"name", "type", "nullable", "metadata"},
        )

    names = tuple(field["name"] for field in fields)

    if names != expected_columns(table):
        raise ValueError(f"Bronze schema columns mismatch: {table}")

    aliases = {
        "smallint": "short",
        "bigint": "long",
        "int": "integer",
        "tinyint": "byte",
    }

    expected_types = {
        field["name"]: aliases.get(field["spark_type"], field["spark_type"])
        for field in CONTRACTS[table]["fields"]
    }

    expected_types.update({name: "string" for name in METADATA_COLUMNS})
    expected_types["_fecha_ingesta"] = "timestamp"

    for field in fields:
        if field["type"] != expected_types[field["name"]]:
            raise ValueError(f"Bronze schema type mismatch: {table}")


def validate_inventory(s3, bucket, owner, prefix, objects):
    """Verify every recorded Parquet object version."""
    if not isinstance(objects, list) or not objects:
        raise ValueError("Missing Bronze Parquet inventory")

    keys = set()

    for entry in objects:
        require_fields(entry, OBJECT_FIELDS)

        key = entry["key"]

        if (
            not isinstance(key, str)
            or not key.startswith(prefix)
            or not key.endswith(".parquet")
            or ".." in key
            or key in keys
        ):
            raise ValueError("Invalid Bronze Parquet key")

        keys.add(key)
        validate_version_id(entry["version_id"])

        if (
            type(entry["size_bytes"]) is not int
            or entry["size_bytes"] <= 0
            or not isinstance(entry["etag"], str)
            or not entry["etag"]
        ):
            raise ValueError("Invalid Bronze Parquet metadata")

        response = s3.head_object(
            Bucket=bucket,
            Key=key,
            VersionId=entry["version_id"],
            ExpectedBucketOwner=owner,
        )

        expected = {
            "VersionId": entry["version_id"],
            "ContentLength": entry["size_bytes"],
            "ETag": entry["etag"],
            "ServerSideEncryption": "AES256",
        }

        if any(response.get(field) != value for field, value in expected.items()):
            raise ValueError("Bronze Parquet version mismatch")

    actual = parquet_inventory(s3, bucket, owner, prefix)

    if actual != objects:
        raise ValueError("Bronze Parquet inventory mismatch")


def read_bronze_publication(
    s3,
    table,
    batch_id,
    bucket,
    owner,
    expected_reference=None,
    *,
    september_approval_sha256=None,
):
    """Verify a complete incremental Bronze publication."""
    september = batch_id == SEPTEMBER
    if september:
        if september_approval_sha256 is None:
            raise ValueError("September batch authorization is required")
        validate_sha256(september_approval_sha256)
        if expected_reference is None:
            raise ValueError("September requires an exact Bronze reference")
    item = read_bronze_control(table, batch_id, bucket, owner)

    if expected_reference is not None:
        from pipelines.silver.source_binding import (
            require_publication_reference,
        )

        require_publication_reference(
            item,
            expected_reference,
        )

    versioning = s3.get_bucket_versioning(
        Bucket=bucket,
        ExpectedBucketOwner=owner,
    )

    if versioning.get("Status") != "Enabled":
        raise ValueError("Bucket versioning is required")

    content = read_versioned_object(
        s3,
        bucket=bucket,
        owner=owner,
        key=item["manifest_key"],
        version_id=item["manifest_version_id"],
        sha256=item["manifest_sha256"],
        max_bytes=1024 * 1024,
    )

    manifest = parse_manifest(content, item["manifest_sha256"])

    fields = (
        MANIFEST_FIELDS | {"authorization_sha256"} if september else MANIFEST_FIELDS
    )
    require_fields(manifest, fields)

    expected = {
        "schema_version": SEPTEMBER_VERSION if september else "1.0.0",
        "batch_id": batch_id,
        "stage": "bronze",
        "status": "PUBLISHED",
        "batch_sha256": item["batch_sha256"],
        "landing_manifest_key": item["landing_manifest_key"],
        "landing_manifest_version_id": (item["landing_manifest_version_id"]),
        "landing_manifest_sha256": (item["landing_manifest_sha256"]),
    }
    if september:
        expected["authorization_sha256"] = september_approval_sha256

    for field, value in expected.items():
        if manifest[field] != value:
            raise ValueError(f"Bronze manifest mismatch: {field}")

    execution_id = manifest["execution_id"]

    prefix = output_prefix(batch_id, execution_id, "cliente", allow_september=september)

    key = prefix.removesuffix("fuente=cliente/") + "_published.json"

    if item["manifest_key"] != key:
        raise ValueError("Bronze execution identity mismatch")

    if september:
        landing_body = read_versioned_object(
            s3,
            bucket=bucket,
            owner=owner,
            key=item["landing_manifest_key"],
            version_id=item["landing_manifest_version_id"],
            sha256=item["landing_manifest_sha256"],
            max_bytes=MAX_MANIFEST_BYTES,
        )
        landing = parse_manifest(landing_body, item["landing_manifest_sha256"])
        contract, contract_sha256 = load_september_contract()
        validate_manifest(
            landing,
            batch_id,
            contract,
            contract_sha256,
            approval_sha256=september_approval_sha256,
        )
        if (
            manifest["batch_sha256"] != landing["batch_sha256"]
            or manifest["ingested_at"] != landing["ingested_at"]
        ):
            raise ValueError("Bronze and Landing batch identity mismatch")
        counts = expected_bronze_counts(landing, contract)
    else:
        counts = expected_counts(batch_id)
    reports = manifest["tables"]

    if not isinstance(reports, list) or len(reports) != len(counts):
        raise ValueError("Invalid Bronze table inventory")

    if type(manifest["total_rows"]) is not int or manifest["total_rows"] != sum(
        counts.values()
    ):
        raise ValueError("Bronze total count mismatch")

    seen = set()

    for report in reports:
        require_fields(report, REPORT_FIELDS)

        name = report["table"]

        if name not in counts or name in seen:
            raise ValueError("Unexpected Bronze table")

        seen.add(name)

        if type(report["rows"]) is not int or report["rows"] != counts[name]:
            raise ValueError("Bronze table count mismatch")

        prefix = output_prefix(batch_id, execution_id, name, allow_september=september)

        if report["parquet_uri"] != f"s3://{bucket}/{prefix}":
            raise ValueError("Unexpected Bronze Parquet URI")

        validate_schema(report["schema"], name)

        validate_inventory(
            s3,
            bucket,
            owner,
            prefix,
            report["objects"],
        )

    if seen != set(counts):
        raise ValueError("Incomplete Bronze publication")

    return {"control": item, "manifest": manifest}
