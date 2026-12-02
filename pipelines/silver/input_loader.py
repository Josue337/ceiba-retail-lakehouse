"""Load exact versioned Silver input references."""

from dataclasses import replace

from pipelines.common.manifest import read_input_manifest
from pipelines.silver.input_contract import validate_silver_input


def read_reference(s3, config, key, version, digest):
    """Reuse the verified manifest reader for nested references."""
    reference_config = replace(
        config,
        manifest_key=key,
        manifest_version_id=version,
        manifest_sha256=digest,
    )

    return read_input_manifest(
        s3,
        reference_config,
    )


def load_silver_inputs(s3, config, *, historical_inventory_key=None):
    """Load the consolidated input and its exact references."""
    if config.stage != "silver":
        raise ValueError("Silver runtime required")

    manifest = validate_silver_input(read_input_manifest(s3, config))

    # Incremental manifests are read only after the Bronze PUBLISHED control
    # record has matched the approved tuple. Historical uses a separate inventory.
    historical = manifest["sources"]["historical"]
    if (
        historical_inventory_key is not None
        and historical["manifest_key"] != historical_inventory_key
    ):
        raise ValueError("Historical inventory differs from protected Glue key")
    inventory = read_reference(
        s3,
        config,
        historical["manifest_key"],
        historical["manifest_version_id"],
        historical["manifest_sha256"],
    )

    reference = manifest["quarantine_authorization"]

    authorization = read_reference(
        s3,
        config,
        reference["key"],
        reference["version_id"],
        reference["sha256"],
    )

    return {
        "input_manifest": manifest,
        "bronze_manifests": {"historical": inventory},
        "quarantine_authorization": authorization,
    }
