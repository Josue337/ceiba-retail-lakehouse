"""Read verified incremental Landing objects from AWS."""

import re
from dataclasses import dataclass

from pipelines.bronze.incremental_manifest import (
    batch_number,
    expected_manifest_key,
    load_contract,
    load_september_contract,
    parse_manifest,
    validate_manifest,
    validate_sha256,
    validate_version_id,
    verify_checksum,
)
from pipelines.ingestion.september_contract import SEPTEMBER

MAX_MANIFEST_BYTES = 1024 * 1024


@dataclass(frozen=True)
class LandingReference:
    """Identify an authorized incremental Landing publication."""

    bucket: str
    batch_id: str
    manifest_key: str
    manifest_version_id: str
    manifest_sha256: str
    approval_sha256: str | None = None

    def __post_init__(self):
        september = self.batch_id == SEPTEMBER
        if september or self.approval_sha256 is not None:
            validate_sha256(self.approval_sha256)
            if not september:
                raise ValueError("Unexpected September authorization")
        number = batch_number(self.batch_id, allow_september=september)

        if self.manifest_key != expected_manifest_key(
            number, allow_september=september
        ):
            raise ValueError("Unexpected manifest key")

        if not isinstance(self.bucket, str) or not re.fullmatch(
            r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]",
            self.bucket,
        ):
            raise ValueError("Invalid bucket name")

        validate_version_id(self.manifest_version_id)
        validate_sha256(self.manifest_sha256)


def read_landing_control(table, reference):
    """Require a confirmed Landing publication in DynamoDB."""
    response = table.get_item(
        Key={
            "batch_id": reference.batch_id,
            "stage": "landing",
        },
        ConsistentRead=True,
    )

    item = response.get("Item")

    if not isinstance(item, dict):
        raise ValueError("Landing control item not found")

    expected = {
        "batch_id": reference.batch_id,
        "stage": "landing",
        "status": "PUBLISHED",
        "destination_bucket": reference.bucket,
        "manifest_key": reference.manifest_key,
        "manifest_version_id": reference.manifest_version_id,
        "manifest_sha256": reference.manifest_sha256,
    }

    for field, value in expected.items():
        if item.get(field) != value:
            raise ValueError(f"Landing control mismatch: {field}")

    owner = item.get("destination_owner")

    if not isinstance(owner, str) or not re.fullmatch(r"[0-9]{12}", owner):
        raise ValueError("Invalid destination owner")

    validate_sha256(item.get("batch_sha256"))

    return item


def read_versioned_object(
    s3,
    *,
    bucket,
    owner,
    key,
    version_id,
    sha256,
    max_bytes,
    expected_size=None,
):
    """Retrieve exact object bytes and verify their integrity."""
    validate_version_id(version_id)
    validate_sha256(sha256)

    response = s3.get_object(
        Bucket=bucket,
        Key=key,
        VersionId=version_id,
        ExpectedBucketOwner=owner,
    )

    body = response["Body"]

    try:
        if response.get("VersionId") != version_id:
            raise ValueError("S3 object version mismatch")

        if response.get("ServerSideEncryption") != "AES256":
            raise ValueError("Unexpected S3 encryption")

        size = response.get("ContentLength")

        if type(size) is not int or not 0 <= size <= max_bytes:
            raise ValueError("Invalid S3 object size")

        if expected_size is not None and size != expected_size:
            raise ValueError("S3 object size mismatch")

        content = body.read(size + 1)

        if len(content) != size:
            raise ValueError("Incomplete S3 object content")

        verify_checksum(content, sha256)

        return content

    finally:
        body.close()


def read_published_manifest(s3, table, reference):
    """Read and validate a confirmed Landing manifest."""
    control = read_landing_control(table, reference)

    content = read_versioned_object(
        s3,
        bucket=reference.bucket,
        owner=control["destination_owner"],
        key=reference.manifest_key,
        version_id=reference.manifest_version_id,
        sha256=reference.manifest_sha256,
        max_bytes=MAX_MANIFEST_BYTES,
    )

    manifest = parse_manifest(
        content,
        reference.manifest_sha256,
    )

    contract, contract_sha256 = (
        load_september_contract()
        if reference.batch_id == SEPTEMBER
        else load_contract()
    )

    validate_manifest(
        manifest,
        reference.batch_id,
        contract,
        contract_sha256,
        approval_sha256=reference.approval_sha256,
    )

    if manifest["batch_sha256"] != control["batch_sha256"]:
        raise ValueError("Landing batch identity mismatch")

    if manifest["ingested_at"] != control.get("ingested_at"):
        raise ValueError("Landing ingestion timestamp mismatch")

    return manifest, control


def read_published_batch(s3, table, reference):
    """Retrieve every verified source in a published batch."""
    manifest, control = read_published_manifest(
        s3,
        table,
        reference,
    )

    sources = {}

    for entry in manifest["files"]:
        sources[entry["name"]] = read_versioned_object(
            s3,
            bucket=reference.bucket,
            owner=control["destination_owner"],
            key=entry["s3_key"],
            version_id=entry["version_id"],
            sha256=entry["sha256"],
            max_bytes=entry["size_bytes"],
            expected_size=entry["size_bytes"],
        )

    return manifest, sources
