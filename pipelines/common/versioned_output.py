"""Write immutable publication manifests to an existing versioned bucket."""

import hashlib
from dataclasses import replace

from botocore.exceptions import ClientError

from pipelines.bronze.incremental_manifest import validate_version_id
from pipelines.common.manifest import read_input_manifest
from pipelines.common.s3_create_only import put_create_only


def current_reference(s3, config, key, digest):
    head = s3.head_object(
        Bucket=config.bucket,
        Key=key,
        ExpectedBucketOwner=config.bucket_owner,
    )
    version = head.get("VersionId")
    validate_version_id(version)
    if head.get("ServerSideEncryption") != "AES256":
        raise ValueError("Unexpected publication manifest encryption")
    read_input_manifest(
        s3,
        replace(
            config,
            manifest_key=key,
            manifest_version_id=version,
            manifest_sha256=digest,
        ),
    )
    return {
        "manifest_key": key,
        "manifest_version_id": version,
        "manifest_sha256": digest,
    }


def put_manifest(s3, config, key, payload, *, metadata=None):
    digest = hashlib.sha256(payload).hexdigest()
    options = {} if metadata is None else {"Metadata": metadata}
    try:
        response = put_create_only(
            s3,
            Bucket=config.bucket,
            Key=key,
            ExpectedBucketOwner=config.bucket_owner,
            Body=payload,
            ContentType="application/json",
            ServerSideEncryption="AES256",
            **options,
        )
    except ClientError as error:
        if error.response["Error"]["Code"] not in {"PreconditionFailed", "412"}:
            raise
        return current_reference(s3, config, key, digest)

    version = response.get("VersionId")
    validate_version_id(version)
    reference = current_reference(s3, config, key, digest)
    if reference["manifest_version_id"] != version:
        raise ValueError("Publication manifest version changed")
    return reference
