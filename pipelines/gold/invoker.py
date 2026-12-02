"""Verify a persisted Gold attempt approval before opening its warehouse."""

import time

from pipelines.common.publication_identity import build_identity
from pipelines.gold.differential import WAREHOUSE_MODEL_VERSION
from pipelines.silver.input_loader import read_reference

EXTRA_ARGUMENTS = (
    "silver_control_table",
    "hmac_secret_id",
    "hmac_secret_version_id",
    "warehouse_secret_id",
    "warehouse_secret_version_id",
    "timestamp_basis",
    "approval_version_id",
    "approval_sha256",
)


def verify_approval(s3, config, args, release_revision, *, clock=time.time):
    if config.artifact_revision != release_revision:
        raise ValueError("Gold artifact revision differs from packaged revision")
    key = f"manifests/gold-approvals/{release_revision}/{config.execution_id}.json"
    approval = read_reference(
        s3, config, key, args["approval_version_id"], args["approval_sha256"]
    )
    if set(approval) != {
        "schema_version",
        "stage",
        "job_name",
        "execution_id",
        "silver_control_table",
        "etl_control_table",
        "warehouse_secret",
        "identity",
        "expires_at",
    } or not isinstance(approval["identity"], dict):
        raise ValueError("Invalid Gold release approval")
    if type(approval["expires_at"]) is not int or approval["expires_at"] <= clock():
        raise ValueError("Gold release approval expired")
    identity = build_identity(
        config,
        expected_generation=approval["identity"].get("expected_generation"),
        expected_predecessor=approval["identity"].get("expected_predecessor"),
        gold_options={
            "hmac_secret_id": args["hmac_secret_id"],
            "hmac_secret_version_id": args["hmac_secret_version_id"],
            "timestamp_basis": args["timestamp_basis"],
            "warehouse_model_version": WAREHOUSE_MODEL_VERSION,
        },
    )
    if (
        approval["schema_version"] != "1.0.0"
        or approval["stage"] != "gold-release-approval"
        or approval["job_name"] != config.job_name
        or approval["execution_id"] != config.execution_id
        or approval["silver_control_table"] != args["silver_control_table"]
        or approval["etl_control_table"] != config.control_table
        or approval["identity"] != identity
        or approval["warehouse_secret"]
        != {
            "id": args["warehouse_secret_id"],
            "version_id": args["warehouse_secret_version_id"],
        }
    ):
        raise ValueError("Gold release approval does not match job arguments")
    return identity
