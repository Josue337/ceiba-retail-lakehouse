"""Validate the consolidated Silver input manifest."""

import re

REQUIRED_BATCHES = frozenset({"historical", "01", "02"})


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

    if set(manifest) != {
        "schema_version",
        "stage",
        "sources",
        "quarantine_authorization",
    }:
        raise ValueError("Invalid Silver input fields")

    if manifest["schema_version"] != "1.0.0":
        raise ValueError("Unsupported manifest version")

    if manifest["stage"] != "silver-input":
        raise ValueError("Invalid manifest stage")

    sources = manifest["sources"]

    if not isinstance(sources, dict) or set(sources) != REQUIRED_BATCHES:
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

    if len(references) != len(REQUIRED_BATCHES):
        raise ValueError("Repeated Bronze reference")

    historical = sources["historical"]["manifest_key"]
    if not historical.startswith("bronze/historical-inventories/"):
        raise ValueError("Invalid historical Bronze inventory key")

    for batch in ("01", "02"):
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
