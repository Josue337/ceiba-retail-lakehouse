"""Deterministic identities for Silver and Gold publications."""

import hashlib
import json
import re

CONTRACT_VERSION = "1.0.0"


def require_text(value, name):
    if (
        not isinstance(value, str)
        or not value
        or value != value.strip()
        or any(ord(char) < 32 for char in value)
    ):
        raise ValueError(f"Invalid {name}")

    return value


def require_hex(value, length, name):
    require_text(value, name)

    if not re.fullmatch(rf"[0-9a-f]{{{length}}}", value):
        raise ValueError(f"Invalid {name}")

    return value


def build_identity(
    config,
    *,
    expected_generation,
    expected_predecessor,
    gold_options=None,
):
    if config.stage not in {"silver", "gold"}:
        raise ValueError("Unsupported publication stage")

    if type(expected_generation) is not int or expected_generation < 0:
        raise ValueError("Invalid expected generation")

    if expected_generation == 0:
        if expected_predecessor is not None:
            raise ValueError("Bootstrap cannot have a predecessor")
    else:
        require_hex(
            expected_predecessor,
            64,
            "expected predecessor",
        )

    version_id = require_text(
        config.manifest_version_id,
        "manifest version",
    )

    if version_id == "null":
        raise ValueError("Unversioned manifest")

    identity = {
        "contract_version": CONTRACT_VERSION,
        "stage": config.stage,
        "bucket": require_text(config.bucket, "bucket"),
        "bucket_owner": require_text(
            config.bucket_owner,
            "bucket owner",
        ),
        "input_manifest": {
            "key": require_text(
                config.manifest_key,
                "manifest key",
            ),
            "version_id": version_id,
            "sha256": require_hex(
                config.manifest_sha256,
                64,
                "manifest digest",
            ),
        },
        "artifact_revision": require_hex(
            config.artifact_revision,
            40,
            "artifact revision",
        ),
        "expected_generation": expected_generation,
        "expected_predecessor": expected_predecessor,
    }

    if config.stage == "silver":
        if gold_options is not None:
            raise ValueError("Unexpected Gold options")

        return identity

    required = {
        "hmac_secret_id",
        "hmac_secret_version_id",
        "timestamp_basis",
        "warehouse_model_version",
    }

    if not isinstance(gold_options, dict) or set(gold_options) != required:
        raise ValueError("Invalid Gold options")

    identity["gold"] = {
        name: require_text(value, name) for name, value in gold_options.items()
    }

    if identity["gold"]["hmac_secret_version_id"] == "null":
        raise ValueError("Unversioned HMAC secret")

    return identity


def publication_fingerprint(identity):
    if not isinstance(identity, dict) or not identity:
        raise ValueError("Missing publication identity")

    payload = json.dumps(
        identity,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")

    return hashlib.sha256(payload).hexdigest()
