"""Read versioned ETL manifests with integrity verification."""

import hashlib
import hmac
import json

MAX_MANIFEST_BYTES = 16 * 1024 * 1024


def reject_duplicate_keys(pairs):
    result = {}

    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate manifest JSON key")

        result[key] = value

    return result


def reject_nonfinite(value):
    raise ValueError("Invalid manifest JSON constant")


def read_input_manifest(s3, config, *, require_sse=False):
    """Read and verify the exact authorized S3 object."""
    response = s3.get_object(
        Bucket=config.bucket,
        Key=config.manifest_key,
        VersionId=config.manifest_version_id,
        ExpectedBucketOwner=config.bucket_owner,
    )

    body = response["Body"]

    try:
        if response.get("VersionId") != config.manifest_version_id:
            raise ValueError("Manifest version mismatch")

        if require_sse and response.get("ServerSideEncryption") != "AES256":
            raise ValueError("Unexpected manifest encryption")

        size = response["ContentLength"]

        if not 0 < size <= MAX_MANIFEST_BYTES:
            raise ValueError("Invalid manifest size")

        raw = body.read(MAX_MANIFEST_BYTES + 1)
    finally:
        body.close()

    if len(raw) != size:
        raise ValueError("Manifest size mismatch")

    actual = hashlib.sha256(raw).hexdigest()

    if not hmac.compare_digest(
        actual,
        config.manifest_sha256,
    ):
        raise ValueError("Manifest SHA-256 mismatch")

    manifest = json.loads(
        raw.decode("utf-8"),
        object_pairs_hook=reject_duplicate_keys,
        parse_constant=reject_nonfinite,
    )

    if not isinstance(manifest, dict):
        raise ValueError("Invalid manifest structure")

    return manifest
