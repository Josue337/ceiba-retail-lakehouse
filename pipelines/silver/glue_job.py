"""AWS Glue 5.0 entry point for Silver."""

import re
import sys

from pipelines.common.glue_arguments import GLUE_ARGUMENTS, resolve_runtime
from pipelines.common.publication_identity import require_hex, require_text
from pipelines.common.s3_create_only import create_s3_client
from pipelines.silver.input_loader import load_silver_inputs
from pipelines.silver.invoker import (
    EXTRA_ARGUMENTS,
    approval_reference,
    require_empty_quarantine,
    verify_approval,
)


def prepare_execution(argv, s3, resolver=None):
    """Validate runtime arguments and versioned input references."""
    config = resolve_runtime(
        "silver",
        argv,
        resolver=resolver,
    )

    inputs = load_silver_inputs(s3, config)

    return config, inputs


def resolve_invocation(argv, resolver):
    names = (*GLUE_ARGUMENTS, *EXTRA_ARGUMENTS)
    for name in names:
        options = [arg for arg in argv[1:] if arg.split("=", 1)[0] == f"--{name}"]
        if len(options) > 1:
            raise ValueError(f"Repeated Silver argument: {name}")
    args = resolver(argv, list(names))
    config = resolve_runtime("silver", argv, resolver=lambda *_: args)
    require_hex(args.get("approval_sha256"), 64, "approval checksum")
    version = require_text(args.get("approval_version_id"), "approval version")
    if version == "null":
        raise ValueError("Unversioned Silver approval")
    table = require_text(args.get("bronze_control_table"), "Bronze control table")
    if (
        not re.fullmatch(r"[A-Za-z0-9_.-]{3,255}", table)
        or table == config.control_table
    ):
        raise ValueError("Silver and Bronze require distinct control tables")
    historical_key = require_text(
        args.get("historical_inventory_key"), "historical key"
    )
    if not re.fullmatch(
        r"bronze/manifests/historical/[A-Za-z0-9_-][A-Za-z0-9_.-]*[.]json",
        historical_key,
    ):
        raise ValueError("Invalid protected historical inventory key")
    return config, args


def invoke(config, args, release_revision, s3, dynamodb, control_client):
    from pipelines.common.control_store import ControlStore
    from pipelines.common.publication_control import PublicationControl

    identity = verify_approval(s3, config, args, release_revision)
    inputs = load_silver_inputs(
        s3, config, historical_inventory_key=args["historical_inventory_key"]
    )
    require_empty_quarantine(inputs["quarantine_authorization"])
    inputs["release_approval"] = approval_reference(config, args, release_revision)
    store = ControlStore(control_client, config.control_table)
    control = PublicationControl(
        store,
        identity,
        owner=config.execution_id,
        bootstrap_authorized=identity["expected_generation"] == 0,
    )
    return execute(
        config, s3, dynamodb.Table(args["bronze_control_table"]), control, inputs
    )


def execute(config, s3, bronze_control, control, inputs):
    from pipelines.common.glue_job import run_glue
    from pipelines.silver.distributed_execution import run_silver

    return run_glue(
        config,
        lambda spark: run_silver(spark, s3, bronze_control, config, control, inputs),
    )


def main(argv=None, *, release_revision=None):
    """Run a packaged Silver release with exact, persistently approved inputs."""
    require_hex(release_revision, 40, "packaged Silver artifact revision")

    import boto3
    from awsglue.utils import getResolvedOptions

    config, args = resolve_invocation(
        sys.argv if argv is None else argv, getResolvedOptions
    )
    session = boto3.session.Session(region_name="us-east-2")
    return invoke(
        config,
        args,
        release_revision,
        create_s3_client(session),
        session.resource("dynamodb"),
        session.client("dynamodb"),
    )


if __name__ == "__main__":
    main()
