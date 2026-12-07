"""Bind committed publication manifests to their control and warehouse receipts."""

import hashlib
from dataclasses import replace

from pipelines.bronze.incremental_manifest import validate_version_id
from pipelines.common.manifest import read_input_manifest
from pipelines.common.publication_identity import publication_fingerprint, require_hex
from pipelines.gold.materialization import PHYSICAL_VERSION, run_prefix
from pipelines.silver.execution import canonical_json, read_current


def read_version(s3, config, reference):
    if set(reference) != {"manifest_key", "manifest_version_id", "manifest_sha256"}:
        raise ValueError("Invalid publication reference")
    validate_version_id(reference["manifest_version_id"])
    require_hex(reference["manifest_sha256"], 64, "manifest checksum")
    return read_input_manifest(s3, replace(config, **reference), require_sse=True)


def read_gold(s3, config, store, expected):
    current, run = read_current(store)
    if current["output_manifest"] != expected:
        raise ValueError("Gold publication is no longer current")
    body = read_version(s3, config, expected)
    identity = body["identity"]
    if (
        body["schema_version"] not in {"1.0.0", PHYSICAL_VERSION}
        or body["stage"] != "gold"
        or identity.get("stage") != "gold"
        or identity.get("bucket") != config.bucket
        or identity.get("bucket_owner") != config.bucket_owner
        or identity != run["identity"]
        or body["fingerprint"] != current["fingerprint"]
        or publication_fingerprint(identity) != current["fingerprint"]
        or body["generation"] != current["generation"]
        or body["generation"] != identity["expected_generation"] + 1
        or expected["manifest_key"]
        != run_prefix(body["execution_id"]) + "_published.json"
    ):
        raise ValueError("Unverified Gold publication")
    return current, body


def check_receipt(reference, body):
    digest = hashlib.sha256(canonical_json(body)).hexdigest()
    if (
        reference["manifest_sha256"] != digest
        or reference["manifest_version_id"] != digest
        or reference["manifest_key"]
        != run_prefix(body["execution_id"]) + "_published.json"
    ):
        raise ValueError("PostgreSQL Gold receipt integrity mismatch")


def check_pointer(pointer, current, body):
    if (
        pointer is None
        or pointer[:5]
        != (
            body["generation"],
            body["silver_generation"],
            body["silver_fingerprint"],
            body["fingerprint"],
            body["execution_id"],
        )
        or pointer[6] != body
        or any(
            pointer[5][field] != current["output_manifest"][field]
            for field in ("manifest_key", "manifest_sha256")
        )
    ):
        raise ValueError("PostgreSQL and DynamoDB current publications differ")
    check_receipt(pointer[5], body)
