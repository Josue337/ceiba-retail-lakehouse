"""Glue 5.0 entrypoint for an approved Gold publication."""

import re
import sys
from os import environ

from pipelines.common.control_store import ControlStore
from pipelines.common.glue_arguments import GLUE_ARGUMENTS, resolve_runtime
from pipelines.common.publication_control import PublicationControl
from pipelines.common.publication_identity import require_hex, require_text
from pipelines.common.s3_create_only import create_s3_client
from pipelines.gold.connection import connect_warehouse, read_secret
from pipelines.gold.invoker import EXTRA_ARGUMENTS, verify_invocation

CA_PATH = "/etc/pki/tls/certs/ca-bundle.crt"


def prepare_execution(argv, resolver=None):
    if resolver is None:
        from awsglue.utils import getResolvedOptions

        resolver = getResolvedOptions
    names = (*GLUE_ARGUMENTS, *EXTRA_ARGUMENTS)
    switches = [argument.split("=", 1)[0] for argument in argv[1:]]
    if any(switches.count(f"--{name}") > 1 for name in names):
        raise ValueError("Repeated Gold argument")
    args = resolver(argv, list(names))
    config = resolve_runtime("gold", argv, resolver=lambda *_: args)
    require_hex(args.get("approval_sha256"), 64, "approval checksum")
    if require_text(args.get("approval_version_id"), "approval version") == "null":
        raise ValueError("Unversioned Gold approval")
    table = require_text(args.get("silver_control_table"), "Silver control table")
    if (
        not re.fullmatch(r"[A-Za-z0-9_.-]{3,255}", table)
        or table == config.control_table
    ):
        raise ValueError("Gold and Silver require distinct control tables")
    for prefix in ("hmac", "warehouse"):
        secret = require_text(args.get(f"{prefix}_secret_id"), f"{prefix} secret ARN")
        if not re.fullmatch(
            rf"arn:aws:secretsmanager:us-east-2:{config.bucket_owner}:secret:[A-Za-z0-9/_+=.@-]+",
            secret,
        ):
            raise ValueError(
                "Gold requires a regional secret ARN in the bucket account"
            )
        version = require_text(
            args.get(f"{prefix}_secret_version_id"), f"{prefix} secret version"
        )
        if not re.fullmatch(r"[A-Za-z0-9_-]{32,64}", version):
            raise ValueError("Invalid Gold secret version")
    if args["hmac_secret_id"] == args["warehouse_secret_id"]:
        raise ValueError("Gold requires independent HMAC and warehouse secrets")
    if args.get("timestamp_basis") not in {"utc", "bogota_wall_clock"}:
        raise ValueError("Invalid Gold timestamp basis")
    return config, args


def invoke(config, args, release_revision, s3, dynamodb, secrets):
    identity, backfill = verify_invocation(s3, config, args, release_revision)
    upstream = ControlStore(dynamodb, args["silver_control_table"])
    own = ControlStore(dynamodb, config.control_table, stage="gold")
    control = PublicationControl(
        own,
        identity,
        owner=config.execution_id,
        bootstrap_authorized=identity["expected_generation"] == 0,
    )
    secret = read_secret(
        secrets,
        args["warehouse_secret_id"],
        version_id=args["warehouse_secret_version_id"],
    )
    with connect_warehouse(secret, CA_PATH) as connection:
        return execute(
            config, s3, secrets, connection, upstream, control, backfill=backfill
        )


def execute(
    config, s3, secrets_client, connection, silver_store, control, *, backfill=None
):
    from pipelines.common.glue_job import run_glue
    from pipelines.gold.distributed_execution import run_gold

    monthly_version = environ.get("CUSTOMER_CEIBA_GOLD_MONTHLY_AGGREGATES")
    return run_glue(
        config,
        lambda spark: run_gold(
            spark,
            s3,
            secrets_client,
            connection,
            config,
            silver_store,
            control,
            backfill=backfill,
            monthly_aggregates_version=monthly_version,
        ),
    )


def main(argv=None, *, release_revision=None):
    require_hex(release_revision, 40, "packaged Gold artifact revision")
    import boto3
    from psycopg import pq

    if pq.__impl__ != "binary":
        raise RuntimeError("Gold requires the packaged psycopg binary wheel")
    config, args = prepare_execution(sys.argv if argv is None else argv)
    session = boto3.session.Session(region_name="us-east-2")
    return invoke(
        config,
        args,
        release_revision,
        create_s3_client(session),
        session.client("dynamodb"),
        session.client("secretsmanager"),
    )


if __name__ == "__main__":
    main()
