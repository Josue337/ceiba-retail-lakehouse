"""Operate the D22 Gold release under the separate AWS operator profiles."""

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path
from uuid import uuid4

import boto3
import psycopg
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from pipelines.common.control_store import ControlStore
from pipelines.common.glue_runtime import parse_runtime
from pipelines.common.manifest import read_input_manifest
from pipelines.common.publication_control import LEASE_SECONDS, PublicationControl
from pipelines.common.publication_identity import build_identity
from pipelines.common.s3_create_only import create_s3_client, put_create_only
from pipelines.gold.differential import WAREHOUSE_MODEL_VERSION
from pipelines.gold.distributed_execution import validate_manifest
from pipelines.gold.execution import read_pointer
from pipelines.gold.invoker import verify_approval
from pipelines.silver.execution import canonical_json, read_current

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist/d22"
REGION = "us-east-2"
JOB = "ceiba-retail-lakehouse-dev-gold"
SILVER_TABLE = "ceiba-retail-lakehouse-dev-silver-control"
GOLD_TABLE = f"{JOB}-control"
RELEASE = json.loads((ROOT / "docs/evidence/d22-release.json").read_text())
REVISION = RELEASE["artifact_revision"]
ARTIFACT_ROOT = f"artifacts/gold/{REVISION}"
SILVER = RELEASE["silver"]
INPUT = {key: value for key, value in SILVER.items() if key.startswith("manifest_")}
DB_OPTIONS = "-c default_transaction_read_only=on -c statement_timeout=15000"


def digest(body):
    return hashlib.sha256(body).hexdigest()


def save(path, value):
    path.write_bytes(canonical_json(value) + b"\n")


def load(path):
    return json.loads(path.read_text())


class Operations:
    def __init__(self, role=None):
        self.session = boto3.Session(region_name=REGION)
        caller = self.session.client("sts").get_caller_identity()
        self.owner = caller["Account"]
        if role and not caller["Arn"].startswith(
            f"arn:aws:sts::{self.owner}:assumed-role/{JOB}-{role}/"
        ):
            raise ValueError(f"Use the Gold {role} role")
        self.bucket = f"ceiba-retail-lakehouse-dev-{self.owner}"
        self.s3 = create_s3_client(self.session)
        self.ddb = self.session.client("dynamodb")
        self.gold = ControlStore(self.ddb, GOLD_TABLE, stage="gold")

    def get_object(self, key, version=None):
        settings = {} if version is None else {"VersionId": version}
        response = self.s3.get_object(
            Bucket=self.bucket, ExpectedBucketOwner=self.owner, Key=key, **settings
        )
        with response["Body"] as stream:
            body = stream.read()
        version_id = response.get("VersionId")
        if (
            not version_id
            or version_id == "null"
            or (version and version_id != version)
            or len(body) != response["ContentLength"]
            or response.get("ServerSideEncryption") != "AES256"
        ):
            raise ValueError("S3 object version, size or encryption mismatch")
        return {
            "manifest_key": key,
            "manifest_version_id": version_id,
            "manifest_sha256": digest(body),
        }, body

    def put_once(self, key, body, content_type):
        try:
            result = put_create_only(
                self.s3,
                Bucket=self.bucket,
                Key=key,
                ExpectedBucketOwner=self.owner,
                Body=body,
                ContentType=content_type,
                ServerSideEncryption="AES256",
            )
            version = result.get("VersionId")
            if not version or version == "null":
                raise ValueError("S3 did not return a version")
        except ClientError as error:
            if error.response["Error"]["Code"] not in {"412", "PreconditionFailed"}:
                raise
            version = None
        reference, existing = self.get_object(key)
        if existing != body or (
            version and version != reference["manifest_version_id"]
        ):
            raise ValueError(f"Existing protected S3 object differs: {key}")
        return reference

    def config(self, execution_id):
        return parse_runtime(
            "gold",
            {
                "JOB_NAME": JOB,
                "bucket": self.bucket,
                "bucket-owner": self.owner,
                "execution-id": execution_id,
                "etl-control-table": GOLD_TABLE,
                "artifact-revision": REVISION,
                **{f"input-{k.replace('_', '-')}": v for k, v in INPUT.items()},
            },
        )

    def check_silver(self, config):
        store = ControlStore(self.ddb, SILVER_TABLE)
        current, run = read_current(store)
        if (
            current["output_manifest"] != INPUT
            or current["generation"] != SILVER["generation"]
            or current["fingerprint"] != SILVER["fingerprint"]
        ):
            raise ValueError("Silver CURRENT is no longer the D22 publication")
        validate_manifest(config, read_input_manifest(self.s3, config), current, run)


def metadata_args(ops, release, preflight):
    args = {"silver_control_table": SILVER_TABLE}
    names = {
        "hmac": ("hmac", "customer-hmac"),
        "warehouse": ("warehouse_secret", "neon-dw"),
    }
    for label, (item, secret_name) in names.items():
        secret = preflight[item]
        expected_arn = (
            f"arn:aws:secretsmanager:{REGION}:{ops.owner}:secret:"
            f"ceiba-retail-lakehouse/dev/{secret_name}-"
        )
        if not secret["arn"].startswith(expected_arn) or (
            secret["version_id"] != release[f"{label}_secret_version_id"]
        ):
            raise ValueError(
                "Secrets Manager metadata differs from the activation plan"
            )
        args[f"{label}_secret_id"] = secret["arn"]
        args[f"{label}_secret_version_id"] = secret["version_id"]
    args["timestamp_basis"] = release["timestamp_basis"]
    return args


def release_files():
    files = {}
    for name, expected in RELEASE["artifacts"].items():
        body = (DIST / "gold" / name).read_bytes()
        if len(body) != expected["size_bytes"] or digest(body) != expected["sha256"]:
            raise ValueError(f"Local Gold artifact differs: {name}")
        files[name] = body
    return files


def publish(ops, args):
    if (
        ops.s3.get_bucket_versioning(
            Bucket=ops.bucket, ExpectedBucketOwner=ops.owner
        ).get("Status")
        != "Enabled"
    ):
        raise ValueError("S3 bucket versioning must be enabled")
    preflight = load(DIST / "preflight.json")
    release = {
        "hmac_secret_version_id": preflight["hmac"]["version_id"],
        "warehouse_secret_version_id": preflight["warehouse_secret"]["version_id"],
        "timestamp_basis": args.timestamp_basis,
    }
    metadata_args(ops, release, preflight)
    versions = {}
    files = release_files()
    # Publish the manifest only after all Glue objects have been checked.
    for name in [*sorted(files.keys() - {"release.json"}), "release.json"]:
        result = ops.put_once(
            f"{ARTIFACT_ROOT}/{name}", files[name], "application/octet-stream"
        )
        versions[name] = result["manifest_version_id"]
    release["artifact_versions"] = versions
    save(
        DIST / "gold.tfvars.json",
        {
            "gold_operations_enabled": True,
            "gold_release": release,
        },
    )
    print("Verified four S3 versions. Wrote dist/d22/gold.tfvars.json")


def check_control(ops, identity, execution_id, recover):
    control = PublicationControl(ops.gold, identity, owner=execution_id)
    records = control.read()
    if records["CURRENT"] is not None:
        raise ValueError("Gold already has a CURRENT publication")
    lock, run = records["LOCK"], records[control.run_id]
    if not recover:
        if lock is not None or run is not None:
            raise ValueError("Gold has an existing attempt. Inspect before recovery")
        return
    if (
        lock is None
        or lock["lease_until"] > int(time.time())
        or lock["active_fingerprint"] != control.fingerprint
        or run is None
        or run["identity"] != identity
        or run["status"] not in {"IN_PROGRESS", "FAILED_RETRYABLE"}
        or run["owner_token"] == execution_id
    ):
        raise ValueError(
            "Gold recovery requires the same identity and an expired lease"
        )


def approval_key(execution_id):
    return f"manifests/gold-approvals/{REVISION}/{execution_id}.json"


def approve(ops, args):
    preflight = load(DIST / "preflight.json")
    release = load(DIST / "gold.tfvars.json")["gold_release"]
    protected = metadata_args(ops, release, preflight)
    work = args.attempt
    work.mkdir(mode=0o700, parents=True, exist_ok=True)
    draft = work / "approval.json"
    previous = load(draft) if draft.exists() else None
    execution = previous["execution_id"] if previous else uuid4().hex
    config = ops.config(execution)
    ops.check_silver(config)
    identity = build_identity(
        config,
        expected_generation=0,
        expected_predecessor=None,
        gold_options={
            "hmac_secret_id": protected["hmac_secret_id"],
            "hmac_secret_version_id": protected["hmac_secret_version_id"],
            "timestamp_basis": protected["timestamp_basis"],
            "warehouse_model_version": WAREHOUSE_MODEL_VERSION,
        },
    )
    check_control(ops, identity, execution, args.recover)
    if not args.recover:
        response = ops.ddb.query(
            TableName=GOLD_TABLE,
            ConsistentRead=True,
            KeyConditionExpression="pipeline_id = :pipeline",
            ExpressionAttributeValues={":pipeline": {"S": ops.gold.pipeline_id}},
            ProjectionExpression="record_id",
            Limit=1,
        )
        if response["Items"] or response.get("LastEvaluatedKey"):
            raise ValueError("Gold control namespace is not empty")
    approval = {
        "schema_version": "1.0.0",
        "stage": "gold-release-approval",
        "job_name": JOB,
        "execution_id": execution,
        "silver_control_table": SILVER_TABLE,
        "etl_control_table": GOLD_TABLE,
        "warehouse_secret": {
            "id": protected["warehouse_secret_id"],
            "version_id": protected["warehouse_secret_version_id"],
        },
        "identity": identity,
        "expires_at": previous["expires_at"] if previous else int(time.time()) + 3600,
    }
    if previous and previous != approval:
        raise ValueError("Stored approval differs from current inputs")
    if approval["expires_at"] <= time.time():
        raise ValueError("Approval expired. Use a new attempt directory")
    if not previous:
        with draft.open("xb") as stream:
            stream.write(canonical_json(approval))
    reference = ops.put_once(
        approval_key(execution), draft.read_bytes(), "application/json"
    )
    save(work / "approval-reference.json", reference)
    fingerprint = PublicationControl(ops.gold, identity).fingerprint
    print(f"Approved execution {execution} with fingerprint {fingerprint}")


def check_job(ops, client, release, runtime):
    job = client.get_job(JobName=JOB)["Job"]
    root = f"s3://{ops.bucket}/{ARTIFACT_ROOT}"
    non_overridable = {
        **{f"--{name}": value for name, value in runtime.items()},
        **{f"--input_{name}": value for name, value in INPUT.items()},
        "--artifact_revision": REVISION,
        "--bucket": ops.bucket,
        "--bucket_owner": ops.owner,
        "--etl_control_table": GOLD_TABLE,
        "--scriptLocation": f"{root}/ceiba_gold_job.py",
        "--extra-py-files": f"{root}/ceiba_gold_lib.zip",
        "--additional-python-modules": f"{root}/ceiba_gold.gluewheels.zip",
        "--python-modules-installer-option": "--no-index",
        "--TempDir": f"s3://{ops.bucket}/artifacts/temp/gold/",
        "--enable-spark-ui": "false",
        "--job-bookmark-option": "job-bookmark-disable",
    }
    actual = job["NonOverridableArguments"]
    if (
        any(actual.get(key) != value for key, value in non_overridable.items())
        or "--spark-event-logs-path" in actual
        or job.get("Command", {}).get("ScriptLocation")
        != non_overridable["--scriptLocation"]
        or job.get("Role") != f"arn:aws:iam::{ops.owner}:role/{JOB}-role"
        or job.get("GlueVersion") != "5.0"
        or job.get("WorkerType") != "G.1X"
        or job.get("NumberOfWorkers") != 4
        or job.get("Timeout") != 30
        or job["Timeout"] * 60 >= LEASE_SECONDS
        or job.get("MaxRetries") != 0
        or job.get("JobRunQueuingEnabled", False)
        or job.get("ExecutionProperty", {}).get("MaxConcurrentRuns") != 1
    ):
        raise ValueError("Deployed Gold job differs from the approved configuration")
    for name, reference in RELEASE["artifacts"].items():
        actual, data = ops.get_object(f"{ARTIFACT_ROOT}/{name}")
        if (
            actual["manifest_version_id"] != release["artifact_versions"][name]
            or actual["manifest_sha256"] != reference["sha256"]
            or len(data) != reference["size_bytes"]
        ):
            raise ValueError(f"Deployed Gold artifact differs: {name}")


def start(ops, args):
    client = ops.session.client(
        "glue", config=Config(retries={"total_max_attempts": 1})
    )
    release = load(DIST / "gold.tfvars.json")["gold_release"]
    runtime = metadata_args(ops, release, load(DIST / "preflight.json"))
    draft = load(args.attempt / "approval.json")
    execution = draft["execution_id"]
    config = ops.config(execution)
    reference = load(args.attempt / "approval-reference.json")
    runtime_approval = {
        "approval_version_id": reference["manifest_version_id"],
        "approval_sha256": reference["manifest_sha256"],
    }
    check_job(ops, client, release, runtime)
    ops.check_silver(config)
    identity = verify_approval(
        ops.s3, config, {**runtime, **runtime_approval}, REVISION
    )
    check_control(ops, identity, execution, args.recover)
    for page in client.get_paginator("get_job_runs").paginate(JobName=JOB):
        if any(
            row.get("Arguments", {}).get("--execution_id") == execution
            or row["JobRunState"] in {"STARTING", "WAITING", "RUNNING", "STOPPING"}
            for row in page["JobRuns"]
        ):
            raise ValueError("Gold is active or the execution was already submitted")
    cli_args = {
        "--execution_id": execution,
        **{f"--{name}": value for name, value in runtime_approval.items()},
    }
    # Record the intent before the single SDK call. A lost response needs inspection.
    with (args.attempt / "start-intent.json").open("xb") as stream:
        stream.write(canonical_json(cli_args))
    response = client.start_job_run(JobName=JOB, Arguments=cli_args)
    save(args.attempt / "job-run.json", {"id": response["JobRunId"]})
    print(response["JobRunId"])


def verify(ops, args):
    approval = load(args.attempt / "approval.json")
    execution = approval["execution_id"]
    control = PublicationControl(ops.gold, approval["identity"], owner=execution)
    records = control.read()
    current, run = records["CURRENT"], records[control.run_id]
    if (
        current is None
        or run is None
        or current["fingerprint"] != control.fingerprint
        or current["generation"] != 1
        or run["status"] != "PUBLISHED"
        or run["identity"] != approval["identity"]
        or run["generation"] != current["generation"]
        or run["output_manifest"] != current["output_manifest"]
        or records["LOCK"] is None
        or records["LOCK"]["lease_until"] != 0
    ):
        raise ValueError("Gold CURRENT is not committed for this identity")
    reference = current["output_manifest"]
    s3_reference, payload = ops.get_object(
        reference["manifest_key"], reference["manifest_version_id"]
    )
    with (
        psycopg.connect(
            service=args.db_service,
            options=DB_OPTIONS,
            sslmode="verify-full",
            channel_binding="require",
            connect_timeout=15,
        ) as connection,
        connection.cursor() as cursor,
    ):
        cursor.execute(
            "SELECT current_database(), current_setting('transaction_read_only')"
        )
        if cursor.fetchone() != ("ceiba_dw", "on"):
            raise ValueError("Receipt verification requires the DW in read-only mode")
        pointer = read_pointer(cursor)
        if pointer is None:
            raise ValueError("Missing PostgreSQL receipt")
        generation, silver_generation, silver_fp, fingerprint, owner, db_ref, body = (
            pointer
        )
        control.validate_manifest(reference, owner)
        cursor.execute(
            "SELECT row_counts FROM dw.etl_publicaciones "
            "WHERE execution_id = %s::uuid AND source_fingerprint = %s",
            (owner, fingerprint),
        )
        audit = cursor.fetchone()
    if (
        s3_reference != reference
        or canonical_json(body) != payload
        or (generation, silver_generation, silver_fp, fingerprint)
        != (1, SILVER["generation"], SILVER["fingerprint"], control.fingerprint)
        or body["execution_id"] != owner
        or body["identity"] != approval["identity"]
        or any(
            db_ref[key] != reference[key] for key in ("manifest_key", "manifest_sha256")
        )
        or db_ref["manifest_version_id"] != reference["manifest_sha256"]
        or audit != (body["row_counts"],)
    ):
        raise ValueError("PostgreSQL, S3 and DynamoDB receipts differ")
    print(
        json.dumps(
            {
                "fingerprint": fingerprint,
                "generation": generation,
                "receipt": reference,
                "row_counts": audit[0],
            },
            indent=2,
        )
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    pub = commands.add_parser("publish")
    pub.add_argument(
        "--timestamp-basis", choices=("utc", "bogota_wall_clock"), required=True
    )
    for name in ("approve", "start", "verify"):
        cmd = commands.add_parser(name)
        cmd.add_argument("--attempt", type=Path, required=True)
        if name != "verify":
            cmd.add_argument("--recover", action="store_true")
        else:
            cmd.add_argument("--db-service", default="ceiba_dw_admin")
    args = parser.parse_args()
    roles = {
        "publish": "publisher",
        "approve": "approver",
        "start": "invoker",
        "verify": "invoker",
    }
    handlers = {
        "publish": publish,
        "approve": approve,
        "start": start,
        "verify": verify,
    }
    try:
        handlers[args.command](Operations(roles[args.command]), args)
    except ClientError as error:
        print(
            f"AWS {error.operation_name}: {error.response['Error']['Code']}",
            file=sys.stderr,
        )
        return 1
    except (BotoCoreError, psycopg.Error) as error:
        print(type(error).__name__, file=sys.stderr)
        return 1
    except (ValueError, KeyError, OSError) as error:
        print(str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
