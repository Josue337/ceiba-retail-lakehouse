"""Draft September documents or verify the committed Gold receipt read-only."""

import argparse
import json
from pathlib import Path

from orchestration.control import Verifier, runtime, silver_input
from orchestration.landing import gate_document, gate_path
from pipelines.common.control_store import ControlStore
from pipelines.gold.publication_manifest import check_pointer, read_gold
from pipelines.ingestion.incremental_source import canonical_json, digest


def read(path):
    return json.loads(Path(path).read_bytes())


def release_approval(settings, stage, ref, expires_at):
    config = runtime(settings, stage, ref)
    binding = settings[stage]
    identity = Verifier(None, None, None, None, settings).identity(stage, config)
    result = {
        "schema_version": "1.0.0",
        "stage": f"{stage}-release-approval",
        "job_name": config.job_name,
        "execution_id": config.execution_id,
        "etl_control_table": config.control_table,
        "identity": identity,
        "expires_at": expires_at,
    }
    protected = binding["protected"]
    if stage == "silver":
        result["bronze_control_table"] = protected["bronze_control_table"]
    else:
        result["silver_control_table"] = protected["silver_control_table"]
        result["warehouse_secret"] = {
            "id": protected["warehouse_secret_id"],
            "version_id": protected["warehouse_secret_version_id"],
        }
    return result


def verify_receipt(connection, current, body):
    from pipelines.gold.execution import read_pointer

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT current_database(), current_setting('transaction_read_only')"
        )
        if cursor.fetchone() != ("ceiba_dw", "on"):
            raise ValueError("Gold receipt viewer must be read-only")
        pointer = read_pointer(cursor)
        check_pointer(pointer, current, body)
        cursor.execute(
            "SELECT row_counts FROM dw.etl_publicaciones "
            "WHERE execution_id = %s::uuid AND source_fingerprint = %s",
            (body["execution_id"], body["fingerprint"]),
        )
        if cursor.fetchone() != (body["row_counts"],):
            raise ValueError("Gold audit counts differ")
        if current["generation"] != 2 or body["silver_generation"] != 2:
            raise ValueError("Unexpected Gold receipt generation")
    return {
        "generation": 2,
        "fingerprint": body["fingerprint"],
        "reference": current["output_manifest"],
    }


def receipt(settings, ref, service, profile):
    import boto3
    import psycopg

    session = boto3.Session(profile_name=profile, region_name="us-east-2")
    config = runtime(settings, "gold", ref)
    store = ControlStore(session.client("dynamodb"), config.control_table, stage="gold")
    current, body = read_gold(session.client("s3"), config, store, ref)
    with psycopg.connect(
        service=service,
        options="-c default_transaction_read_only=on",
        sslmode="verify-full",
        channel_binding="require",
        connect_timeout=15,
    ) as connection:
        return verify_receipt(connection, current, body)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for action in ("silver-input", "approval", "gate", "receipt"):
        command = sub.add_parser(action)
        command.add_argument("--output", type=Path, required=True)
        command.add_argument("--settings", type=Path, required=True)
        if action in {"silver-input", "receipt", "approval"}:
            command.add_argument("--input", type=Path, required=True)
        if action == "approval":
            command.add_argument("--stage", choices=["silver", "gold"], required=True)
        if action == "gate":
            command.add_argument(
                "--stage", choices=["start", "silver", "gold", "final"], required=True
            )
            command.add_argument("--execution", required=True)
            command.add_argument("--fields", type=Path, required=True)
        if action in {"gate", "approval"}:
            command.add_argument("--expires-at", type=int, required=True)
        if action == "receipt":
            command.add_argument("--db-service", required=True)
            command.add_argument("--profile", default="ceiba")
    args = parser.parse_args()
    settings = read(args.settings)
    if args.action == "silver-input":
        document = silver_input(settings, read(args.input))
    elif args.action == "approval":
        document = release_approval(
            settings, args.stage, read(args.input), args.expires_at
        )
    elif args.action == "gate":
        import time

        fields = {
            "start": "candidate versions reception launch_bronze",
            "silver": "launch approval input",
            "gold": "launch approval",
            "final": "silver gold receipt reconciled",
        }
        document = {
            **read(args.fields),
            "execution": args.execution,
            "revision": settings["revision"],
            "stage": args.stage,
            "expires_at": args.expires_at,
        }
        gate_document(
            canonical_json(document),
            args.execution,
            settings["revision"],
            args.stage,
            fields[args.stage],
            now=time.time(),
        )
    else:
        document = receipt(settings, read(args.input), args.db_service, args.profile)
    body = canonical_json(document)
    with args.output.open("xb") as output:
        output.write(body)
    result = {"sha256": digest(body)}
    if args.action == "gate":
        result["key"] = gate_path(args.execution, args.stage)
    elif args.action == "silver-input":
        result["key"] = f"manifests/silver-input/{digest(body)}.json"
    elif args.action == "approval":
        result["key"] = (
            f"manifests/{args.stage}-approvals/{settings[args.stage]['revision']}/"
            f"{settings[args.stage]['execution']}.json"
        )
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
