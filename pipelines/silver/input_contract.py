"""Validate the consolidated Silver input manifest."""

import re

from pipelines.bronze.incremental_manifest import validate_sha256

REQUIRED_BATCHES = frozenset({"historical", "01", "02"})
SEPTEMBER_BATCHES = REQUIRED_BATCHES | {"03"}


def validate_reference(reference, fields, prefix):
    """Validate an exact versioned object reference."""
    if not isinstance(reference, dict):
        raise ValueError("Invalid object reference")

    if set(reference) != set(fields):
        raise ValueError("Invalid reference fields")

    key, version, digest = (reference[field] for field in fields)

    if (
        not isinstance(key, str)
        or not key.startswith(prefix)
        or not key.endswith(".json")
        or not re.fullmatch(r"[A-Za-z0-9_./=-]+", key)
        or any(part in {"", ".", ".."} for part in key.split("/"))
    ):
        raise ValueError("Invalid reference key")

    if (
        not isinstance(version, str)
        or not version.strip()
        or version == "null"
        or version != version.strip()
    ):
        raise ValueError("Invalid reference version")

    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("Invalid reference SHA-256")


def validate_silver_input(manifest):
    """Reject incomplete or unauthorized input batches."""
    if not isinstance(manifest, dict):
        raise ValueError("Invalid Silver input manifest")

    fields = {
        "schema_version",
        "stage",
        "sources",
        "quarantine_authorization",
    }
    version = manifest.get("schema_version")
    if version == "1.0.0":
        batches = REQUIRED_BATCHES
    elif version == "2.0.0":
        batches = SEPTEMBER_BATCHES
        fields.add("september_approval_sha256")
    else:
        raise ValueError("Unsupported manifest version")
    if set(manifest) != fields:
        raise ValueError("Invalid Silver input fields")
    if version == "2.0.0":
        validate_sha256(manifest["september_approval_sha256"])

    if manifest["stage"] != "silver-input":
        raise ValueError("Invalid manifest stage")

    sources = manifest["sources"]

    if not isinstance(sources, dict) or set(sources) != batches:
        raise ValueError("Invalid Silver source batches")

    for reference in sources.values():
        validate_reference(
            reference,
            (
                "manifest_key",
                "manifest_version_id",
                "manifest_sha256",
            ),
            "bronze/",
        )

    references = {
        (
            reference["manifest_key"],
            reference["manifest_version_id"],
        )
        for reference in sources.values()
    }

    if len(references) != len(batches):
        raise ValueError("Repeated Bronze reference")

    historical = sources["historical"]["manifest_key"]
    if not historical.startswith("bronze/manifests/historical/"):
        raise ValueError("Invalid historical Bronze inventory key")

    for batch in sorted(batches - {"historical"}):
        key = sources[batch]["manifest_key"]
        if not re.fullmatch(
            rf"bronze/incremental/lote={batch}/runs/[0-9a-f]{{32}}/_published\.json",
            key,
        ):
            raise ValueError("Invalid incremental Bronze manifest key")

    validate_reference(
        manifest["quarantine_authorization"],
        ("key", "version_id", "sha256"),
        "manifests/authorizations/",
    )

    return manifest
