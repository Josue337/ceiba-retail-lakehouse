"""AWS Glue entry point for incremental Bronze processing."""

import argparse
import base64
import hashlib
import json

import boto3

from pipelines.bronze.incremental_control import BronzeControl
from pipelines.bronze.incremental_manifest import (
    batch_number,
    expected_bronze_counts,
    load_contract,
    load_september_contract,
    validate_sha256,
    validate_version_id,
)
from pipelines.bronze.incremental_reader import (
    LandingReference,
    read_published_batch,
    read_published_manifest,
    read_versioned_object,
)
from pipelines.bronze.incremental_writer import (
    output_prefix,
    parquet_inventory,
    write_batch,
)
from pipelines.ingestion.incremental_source import (
    canonical_json,
    digest,
)
from pipelines.ingestion.september_contract import SEPTEMBER, SEPTEMBER_VERSION


def parse_args(argv=None):
    """Read the incremental Glue job arguments."""
    parser = argparse.ArgumentParser(description=__doc__)

    parser.add_argument("--bucket", required=True)
    parser.add_argument(
        "--batch-id",
        required=True,
        choices=["lote_01", "lote_02", SEPTEMBER],
    )
    parser.add_argument("--manifest-key", required=True)
    parser.add_argument("--manifest-version-id", required=True)
    parser.add_argument("--manifest-sha256", required=True)
    parser.add_argument("--september-approval-sha256")
    parser.add_argument("--control-table", required=True)
    parser.add_argument("--etl-control-table", required=True)

    args, _ = parser.parse_known_args(argv)

    if args.control_table == args.etl_control_table:
        parser.error("Landing and ETL control tables must be different")
    if args.batch_id == SEPTEMBER:
        try:
            validate_sha256(args.september_approval_sha256)
        except ValueError:
            parser.error("September requires an authorized SHA-256")
    elif args.september_approval_sha256 is not None:
        parser.error("Unexpected September approval")

    return args


def publish_manifest(s3, bucket, owner, key, manifest):
    """Write and verify a versioned Bronze manifest."""
    body = canonical_json(manifest)
    sha256 = digest(body)

    checksum = base64.b64encode(hashlib.sha256(body).digest()).decode("ascii")

    result = s3.put_object(
        Bucket=bucket,
        ExpectedBucketOwner=owner,
        Key=key,
        Body=body,
        ContentType="application/json",
        ServerSideEncryption="AES256",
        ChecksumSHA256=checksum,
    )

    version = result.get("VersionId")
    validate_version_id(version)

    read_versioned_object(
        s3,
        bucket=bucket,
        owner=owner,
        key=key,
        version_id=version,
        sha256=sha256,
        max_bytes=len(body),
        expected_size=len(body),
    )

    return {
        "manifest_key": key,
        "manifest_version_id": version,
        "manifest_sha256": sha256,
    }


def verify_published(s3, reference, owner, item, expected):
    """Verify an existing publication without rewriting it."""
    body = read_versioned_object(
        s3,
        bucket=reference.bucket,
        owner=owner,
        key=item["manifest_key"],
        version_id=item["manifest_version_id"],
        sha256=item["manifest_sha256"],
        max_bytes=1024 * 1024,
    )

    manifest = json.loads(body)

    if canonical_json(manifest) != body:
        raise ValueError("Noncanonical Bronze manifest")

    execution_id = manifest.get("execution_id")
    september = reference.batch_id == SEPTEMBER

    prefix = output_prefix(
        reference.batch_id,
        execution_id,
        "cliente",
        allow_september=september,
    )

    expected_key = prefix.removesuffix("fuente=cliente/") + "_published.json"

    if item["manifest_key"] != expected_key:
        raise ValueError("Unexpected Bronze manifest key")

    if (
        manifest.get("schema_version") != (SEPTEMBER_VERSION if september else "1.0.0")
        or (
            september
            and manifest.get("authorization_sha256") != reference.approval_sha256
        )
        or manifest.get("landing_manifest_key") != reference.manifest_key
        or manifest.get("landing_manifest_version_id") != reference.manifest_version_id
        or manifest["batch_id"] != reference.batch_id
        or manifest["batch_sha256"] != item["batch_sha256"]
        or manifest["landing_manifest_sha256"] != reference.manifest_sha256
        or manifest["stage"] != "bronze"
        or manifest["status"] != "PUBLISHED"
    ):
        raise ValueError("Published Bronze identity mismatch")

    reports = manifest["tables"]
    counts = {report["table"]: report["rows"] for report in reports}

    if (
        len(reports) != len(expected)
        or counts != expected
        or manifest.get("total_rows") != sum(expected.values())
        or any(type(report["rows"]) is not int for report in reports)
    ):
        raise ValueError("Published Bronze count mismatch")

    for report in reports:
        uri = report["parquet_uri"]
        base = f"s3://{reference.bucket}/"

        prefix = output_prefix(
            reference.batch_id,
            execution_id,
            report["table"],
            allow_september=september,
        )

        if uri != base + prefix:
            raise ValueError("Unexpected Bronze output path")

        actual = parquet_inventory(
            s3,
            reference.bucket,
            owner,
            prefix,
        )

        if actual != report["objects"]:
            raise ValueError("Published Bronze inventory mismatch")

    return {
        "batch_id": reference.batch_id,
        "status": "ALREADY_PUBLISHED",
        "rows": sum(counts.values()),
    }


def run(spark, s3, landing_table, etl_table, reference):
    """Process a verified batch using isolated control tables."""
    if landing_table is etl_table or landing_table.name == etl_table.name:
        raise ValueError("Landing and ETL control tables must be different")

    from pipelines.bronze.incremental_distributed import (
        transform_verified_batch,
    )

    manifest, landing = read_published_manifest(s3, landing_table, reference)

    owner = landing["destination_owner"]

    september = reference.batch_id == SEPTEMBER
    contract, _ = (
        load_september_contract()
        if reference.batch_id == SEPTEMBER
        else load_contract()
    )
    expected = expected_bronze_counts(manifest, contract)

    versioning = s3.get_bucket_versioning(
        Bucket=reference.bucket,
        ExpectedBucketOwner=owner,
    )

    if versioning.get("Status") != "Enabled":
        raise ValueError("Bucket versioning is required")

    control = BronzeControl(
        etl_table,
        reference,
        manifest["batch_sha256"],
        owner,
    )

    item = control.claim()

    if item["status"] == "PUBLISHED":
        return verify_published(s3, reference, owner, item, expected)

    def renew():
        nonlocal item
        item = control.renew(item)

    try:
        verified, sources = read_published_batch(s3, landing_table, reference)

        if verified != manifest:
            raise ValueError("Landing manifest changed")

        renew()

        if september:
            tables = transform_verified_batch(
                spark, verified, sources, approval_sha256=reference.approval_sha256
            )
        else:
            tables = transform_verified_batch(spark, verified, sources)

        reports = write_batch(
            spark,
            s3,
            reference.bucket,
            owner,
            reference.batch_id,
            control.owner,
            tables,
            expected,
            renew,
        )

        counts = {report["table"]: report["rows"] for report in reports}

        if len(reports) != len(expected) or counts != expected:
            raise ValueError("Bronze batch reconciliation failed")

        renew()

        number = batch_number(reference.batch_id, allow_september=september)

        key = f"bronze/incremental/lote={number}/runs/{control.owner}/_published.json"

        publication = {
            "schema_version": "1.0.0",
            "batch_id": reference.batch_id,
            "batch_sha256": manifest["batch_sha256"],
            "landing_manifest_key": reference.manifest_key,
            "landing_manifest_version_id": (reference.manifest_version_id),
            "landing_manifest_sha256": reference.manifest_sha256,
            "stage": "bronze",
            "status": "PUBLISHED",
            "ingested_at": manifest["ingested_at"],
            "execution_id": control.owner,
            "tables": reports,
            "total_rows": sum(counts.values()),
        }
        if september:
            publication["schema_version"] = SEPTEMBER_VERSION
            publication["authorization_sha256"] = reference.approval_sha256

        metadata = publish_manifest(
            s3,
            reference.bucket,
            owner,
            key,
            publication,
        )

        control.complete(item, metadata)

        return {
            **metadata,
            "batch_id": reference.batch_id,
            "status": "PUBLISHED",
            "rows": sum(counts.values()),
        }

    except Exception as error:
        try:
            control.fail(
                item,
                retryable=not isinstance(error, ValueError),
            )
        except Exception:
            # Preserve the original processing failure.
            pass

        raise


def main():
    """Execute the incremental Bronze Glue job."""
    from pyspark.sql import SparkSession

    args = parse_args()

    reference = LandingReference(
        bucket=args.bucket,
        batch_id=args.batch_id,
        manifest_key=args.manifest_key,
        manifest_version_id=args.manifest_version_id,
        manifest_sha256=args.manifest_sha256,
        approval_sha256=args.september_approval_sha256,
    )

    s3 = boto3.client("s3", region_name="us-east-2")

    dynamodb = boto3.resource(
        "dynamodb",
        region_name="us-east-2",
    )

    landing_table = dynamodb.Table(args.control_table)
    etl_table = dynamodb.Table(args.etl_control_table)

    spark = SparkSession.builder.appName("ceiba-bronze-incremental").getOrCreate()

    spark.sparkContext.setLogLevel("ERROR")

    try:
        result = run(spark, s3, landing_table, etl_table, reference)
        print(json.dumps(result), flush=True)
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
