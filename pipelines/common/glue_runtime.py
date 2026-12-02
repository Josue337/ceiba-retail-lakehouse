"""Shared runtime arguments for Silver and Gold Glue jobs."""

import re
from dataclasses import dataclass

COMMON_ARGUMENTS = (
    "JOB_NAME",
    "bucket",
    "bucket-owner",
    "execution-id",
    "etl-control-table",
    "input-manifest-key",
    "input-manifest-version-id",
    "input-manifest-sha256",
    "artifact-revision",
)


@dataclass(frozen=True)
class RuntimeConfig:
    stage: str
    job_name: str
    bucket: str
    bucket_owner: str
    execution_id: str
    control_table: str
    manifest_key: str
    manifest_version_id: str
    manifest_sha256: str
    artifact_revision: str

    @property
    def output_prefix(self):
        return f"{self.stage}/runs/execution_id={self.execution_id}/"

    @property
    def output_uri(self):
        return f"s3://{self.bucket}/{self.output_prefix}"


def parse_runtime(stage, args):
    """Validate the shared runtime contract."""
    if stage not in {"silver", "gold"}:
        raise ValueError("Unsupported ETL stage")

    for name in COMMON_ARGUMENTS:
        value = args.get(name)

        if (
            not isinstance(value, str)
            or not value
            or value != value.strip()
            or any(ord(char) < 32 for char in value)
        ):
            raise ValueError(f"Invalid argument: {name}")

    if not re.fullmatch(
        r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]",
        args["bucket"],
    ):
        raise ValueError("Invalid bucket")

    if not re.fullmatch(
        r"[0-9]{12}",
        args["bucket-owner"],
    ):
        raise ValueError("Invalid bucket owner")

    if not re.fullmatch(
        r"[0-9a-f]{32}",
        args["execution-id"],
    ):
        raise ValueError("Invalid execution identifier")

    if not re.fullmatch(
        r"[0-9a-f]{64}",
        args["input-manifest-sha256"],
    ):
        raise ValueError("Invalid manifest SHA-256")

    if not re.fullmatch(
        r"[0-9a-f]{40}",
        args["artifact-revision"],
    ):
        raise ValueError("Invalid artifact revision")

    if not re.fullmatch(
        r"[A-Za-z0-9_.-]{3,255}",
        args["etl-control-table"],
    ):
        raise ValueError("Invalid ETL control table")

    key = args["input-manifest-key"]

    expected_prefix = "manifests/silver-input/" if stage == "silver" else "silver/runs/"

    if (
        not key.startswith(expected_prefix)
        or not key.endswith(".json")
        or any(part in {"", ".", ".."} for part in key.split("/"))
        or not re.fullmatch(
            r"[A-Za-z0-9_./=-]+",
            key,
        )
    ):
        raise ValueError("Invalid input manifest key")

    if args["input-manifest-version-id"] == "null":
        raise ValueError("Unversioned input manifest")

    return RuntimeConfig(
        stage=stage,
        job_name=args["JOB_NAME"],
        bucket=args["bucket"],
        bucket_owner=args["bucket-owner"],
        execution_id=args["execution-id"],
        control_table=args["etl-control-table"],
        manifest_key=key,
        manifest_version_id=args["input-manifest-version-id"],
        manifest_sha256=args["input-manifest-sha256"],
        artifact_revision=args["artifact-revision"],
    )
