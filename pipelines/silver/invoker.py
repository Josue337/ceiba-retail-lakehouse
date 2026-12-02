"""Bind a Silver job to a persisted, attempt-specific release approval."""

import time

from pipelines.common.publication_identity import build_identity
from pipelines.silver.input_loader import read_reference

EXTRA_ARGUMENTS = (
    "bronze_control_table",
    "historical_inventory_key",
    "approval_version_id",
    "approval_sha256",
)

EMPTY_QUARANTINE = {
    "schema_version": "1.0.0",
    "stage": "silver-quarantine-authorization",
    "keys": [],
}


def approval_reference(config, args, revision):
    return {
        "key": f"manifests/silver-approvals/{revision}/{config.execution_id}.json",
        "version_id": args["approval_version_id"],
        "sha256": args["approval_sha256"],
    }


def verify_approval(s3, config, args, release_revision, *, clock=time.time):
    if config.artifact_revision != release_revision:
        raise ValueError("Silver artifact revision differs from packaged revision")

    ref = approval_reference(config, args, release_revision)
    approval = read_reference(s3, config, ref["key"], ref["version_id"], ref["sha256"])
    if set(approval) != {
        "schema_version",
        "stage",
        "job_name",
        "execution_id",
        "bronze_control_table",
        "etl_control_table",
        "identity",
        "expires_at",
    } or not isinstance(approval["identity"], dict):
        raise ValueError("Invalid Silver release approval")

    if type(approval["expires_at"]) is not int or approval["expires_at"] <= clock():
        raise ValueError("Silver release approval expired")

    identity = build_identity(
        config,
        expected_generation=approval["identity"].get("expected_generation"),
        expected_predecessor=approval["identity"].get("expected_predecessor"),
    )
    if (
        approval["schema_version"] != "1.0.0"
        or approval["stage"] != "silver-release-approval"
        or approval["job_name"] != config.job_name
        or approval["execution_id"] != config.execution_id
        or approval["etl_control_table"] != config.control_table
        or approval["bronze_control_table"] != args["bronze_control_table"]
        or approval["identity"] != identity
    ):
        raise ValueError("Silver release approval does not match job arguments")
    return identity


def require_empty_quarantine(document):
    if document != EMPTY_QUARANTINE:
        raise ValueError(
            "This Silver release requires an empty quarantine authorization"
        )
