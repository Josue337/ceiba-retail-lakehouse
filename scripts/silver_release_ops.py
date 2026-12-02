"""Build, inspect and operate approved Silver releases."""

import argparse
import base64
import hashlib
import json
import os
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

ROOT = Path(__file__).resolve().parents[1]
BOOTSTRAP = json.loads(
    (ROOT / "docs/evidence/silver-bootstrap-release.json").read_bytes()
)
REVISION = BOOTSTRAP["artifact_revision"]
LEGACY_REVISION = BOOTSTRAP["base_revision"]
INTEGRATION_BASE = "5062eb911ae092bd7a1187c97ba6e7a2d892bed3"
FIRST_EXECUTION = "dc7c986ed8e94e72bece7864dea1eef7"
TIMEOUT_EXECUTION = "dbc9bc6d85964b17bc4195d03cc6aac4"
TIMEOUT_RUN = "jr_fc8839dde8832c6cef15a9cc4c6992d39dbd357710bd3b7631cbc5367a24f6a8"
TIMEOUT_RECORD = "RUN#825a1b408ea07fd23e3a6eefb29bd441861628009bef0f7278352faf7307350e"
REGION = "us-east-2"
JOB = "ceiba-retail-lakehouse-dev-silver"
BRONZE = "ceiba-retail-lakehouse-dev-etl-batches"
SILVER = f"{JOB}-control"
INVENTORY_SHA256 = "d64dd604578f68270a2915bb394eb43659e8d2d89b2363e9b4a92306a1bf5ff5"
INVENTORY_KEY = f"bronze/manifests/historical/{INVENTORY_SHA256}.json"
FILES = {
    name: (spec["size_bytes"], spec["sha256"])
    for name, spec in BOOTSTRAP["files"].items()
}
ARTIFACTS = ("ceiba_silver_job.py", "ceiba_silver_lib.zip", "release.json")
HIST_FIELDS = ("key", "version_id", "size_bytes", "etag")
REF_FIELDS = ("manifest_key", "manifest_version_id", "manifest_sha256")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(body):
    return hashlib.sha256(body).hexdigest()


def json_bytes(data):
    return (json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n").encode()


def load(path):
    from pipelines.common.manifest import reject_duplicate_keys, reject_nonfinite

    return json.loads(
        path.read_bytes(),
        object_pairs_hook=reject_duplicate_keys,
        parse_constant=reject_nonfinite,
    )


def save(path, body):
    try:
        with path.open("xb") as stream:
            stream.write(body)
    except FileExistsError:
        require(path.read_bytes() == body, f"Different local file exists: {path.name}")


def artifact_path(root, name):
    return root / name if name == "quarantine-empty.json" else root / "a" / name


def artifact_key(name, revision=REVISION):
    return f"artifacts/silver/{revision}/{name}"


def event_prefix(revision):
    return f"artifacts/spark-events/silver/{revision}/"


def require_candidate_revision(revision):
    from pipelines.common.publication_identity import require_hex

    require_hex(revision, 40, "Git release revision")
    resolved = subprocess.check_output(
        ["git", "rev-parse", "--verify", f"{revision}^{{commit}}"], cwd=ROOT, text=True
    ).strip()
    require(revision == resolved, "Provide the full committed Git revision")
    subprocess.run(
        ["git", "merge-base", "--is-ancestor", INTEGRATION_BASE, revision],
        cwd=ROOT,
        check=True,
    )
    for path in (
        "pipelines/common/s3_create_only.py",
        "pipelines/silver/distributed_execution.py",
    ):
        subprocess.run(
            ["git", "cat-file", "-e", f"{revision}:{path}"], cwd=ROOT, check=True
        )


def build_bootstrap(root, baseline):
    from io import BytesIO

    patch = Path(__file__).with_name("silver_bootstrap.patch").read_bytes()
    require(digest(patch) == BOOTSTRAP["patch_sha256"], "Silver patch hash mismatch")
    library = artifact_path(baseline, "ceiba_silver_lib.zip").read_bytes()
    require(
        digest(library) == BOOTSTRAP["base_library_sha256"],
        "Expected the original D21.2 Silver ZIP",
    )
    revision = digest(
        f"ceiba-silver-bootstrap-v1\n{LEGACY_REVISION}\n{digest(library)}\n".encode()
        + patch
    )[:40]
    require(revision == REVISION, "Corrected Silver revision mismatch")

    entrypoint = "pipelines/silver/glue_job.py"
    patched = BytesIO()
    with ZipFile(BytesIO(library)) as original, ZipFile(patched, "w") as bundle:
        with TemporaryDirectory() as checkout:
            path = Path(checkout) / entrypoint
            path.parent.mkdir(parents=True)
            path.write_bytes(original.read(entrypoint))
            subprocess.run(["git", "apply", "-"], input=patch, cwd=checkout, check=True)
            source = path.read_bytes()
        for entry in original.infolist():
            body = source if entry.filename == entrypoint else original.read(entry)
            bundle.writestr(entry, body)

    overrides = {
        "ceiba_silver_job.py": (
            "from pipelines.silver.glue_job import main\n\n"
            f'if __name__ == "__main__":\n    main(release_revision="{revision}")\n'
        ).encode(),
        "ceiba_silver_lib.zip": patched.getvalue(),
    }
    overrides["release.json"] = (
        json.dumps(
            {
                "artifact_revision": revision,
                "base_revision": LEGACY_REVISION,
                "patch_sha256": digest(patch),
                "artifacts": {
                    name: {"size_bytes": len(body), "sha256": digest(body)}
                    for name, body in overrides.items()
                },
            },
            indent=2,
            sort_keys=True,
        )
        + "\n"
    ).encode()
    overrides["quarantine-empty.json"] = artifact_path(
        baseline, "quarantine-empty.json"
    ).read_bytes()
    for name, body in overrides.items():
        require((len(body), digest(body)) == FILES[name], f"Build mismatch: {name}")
    (root / "a").mkdir(parents=True, exist_ok=False)
    for name, body in overrides.items():
        save(artifact_path(root, name), body)


def check_release(root, revision):
    specifications = FILES
    if revision != REVISION:
        manifest = load(artifact_path(root, "release.json"))
        artifacts = manifest["artifacts"]
        require(
            manifest["artifact_revision"] == revision
            and set(artifacts) == set(ARTIFACTS) - {"release.json"},
            "Release manifest does not describe the selected revision",
        )
        specifications = {
            name: (report["size_bytes"], report["sha256"])
            for name, report in artifacts.items()
        }
        specifications["quarantine-empty.json"] = FILES["quarantine-empty.json"]
        library = artifact_path(root, "ceiba_silver_lib.zip")
        with ZipFile(library) as archive:
            module = "pipelines/common/s3_create_only.py"
            require(archive.testzip() is None, "Corrupt Silver library ZIP")
            commit_source = subprocess.check_output(
                ["git", "show", f"{revision}:{module}"], cwd=ROOT
            )
            require(archive.read(module) == commit_source, "Unverified S3 module")
        script = artifact_path(root, "ceiba_silver_job.py").read_text()
        require(
            f'main(release_revision="{revision}")' in script,
            "Script does not embed the selected commit",
        )
    for name, expected in specifications.items():
        body = artifact_path(root, name).read_bytes()
        require((len(body), digest(body)) == expected, f"Release mismatch: {name}")

    from pipelines.silver import invoker

    zip_path = str(artifact_path(root, "ceiba_silver_lib.zip").resolve())
    require(
        invoker.__spec__.origin.startswith(zip_path + "/"),
        "Load the reviewed ZIP first on PYTHONPATH",
    )
    return specifications


def prepare(root, work, candidate):
    from pipelines.bronze.landing import load_contract
    from pipelines.silver.historical_inventory import validate_inventory
    from pipelines.silver.input_contract import validate_reference
    from pipelines.silver.invoker import require_empty_quarantine

    original = load(candidate)
    sources = original["sources"]
    require(
        original["total_rows"]
        == sum(report["rows"] for report in sources.values())
        == 3872647
        and original["total_files"]
        == sum(len(s["objects"]) for s in sources.values())
        == 29
        and original["total_bytes"]
        == sum(obj["size_bytes"] for s in sources.values() for obj in s["objects"])
        == 382508334
        and all(
            s["rows"] == sum(obj["rows"] for obj in s["objects"])
            for s in sources.values()
        ),
        "Historical reconciliation mismatch",
    )
    _, contract_digest = load_contract()
    official = {
        "schema_version": "1.0.0",
        "stage": "bronze-historical-inventory",
        "contract_sha256": contract_digest,
        "sources": {
            name: {
                "rows": report["rows"],
                "objects": [
                    {field: obj[field] for field in HIST_FIELDS}
                    for obj in report["objects"]
                ],
            }
            for name, report in sources.items()
        },
    }
    validate_inventory(official)
    quarantine = artifact_path(root, "quarantine-empty.json").read_bytes()
    require_empty_quarantine(json.loads(quarantine))

    evidence_path = (
        Path(__file__).resolve().parents[1]
        / "docs/evidence/bronze-incremental-validation.json"
    )
    evidence = load(evidence_path)
    batches = evidence["batches"]
    require(
        {batch["batch_id"] for batch in batches} == {"lote_01", "lote_02"}
        and len(batches) == 2
        and sum(batch["total_rows"] for batch in batches) == 471591
        and sum(t["files"] for b in batches for t in b["tables"].values()) == 32
        and all(batch["publication_status"] == "PUBLISHED" for batch in batches),
        "Incremental Bronze evidence mismatch",
    )
    incremental = {}
    for batch in batches:
        number = batch["batch_id"].removeprefix("lote_")
        ref = {field: batch[field] for field in REF_FIELDS}
        validate_reference(ref, REF_FIELDS, f"bronze/incremental/lote={number}/runs/")
        incremental[number] = ref

    save(work / "historical-inventory.json", json_bytes(official))
    save(work / "historical-inventory-evidence.json", candidate.read_bytes())
    save(work / "quarantine-empty.json", quarantine)
    save(work / "bronze-input-references.json", json_bytes(incremental))


def check_bucket(s3, bucket, owner):
    versioning = s3.get_bucket_versioning(Bucket=bucket, ExpectedBucketOwner=owner)
    require(versioning.get("Status") == "Enabled", "S3 versioning must be enabled")


def inspect_object(s3, bucket, owner, key, body, version=None):
    kwargs = {"Bucket": bucket, "Key": key, "ExpectedBucketOwner": owner}
    current = s3.head_object(**kwargs)
    actual_version = current.get("VersionId")
    require(
        isinstance(actual_version, str)
        and actual_version not in {"", "null"}
        and (version is None or actual_version == version)
        and current.get("ServerSideEncryption") == "AES256"
        and current["ContentLength"] == len(body),
        f"Unexpected current S3 metadata: {key}",
    )
    response = s3.get_object(**kwargs, VersionId=actual_version)
    with response["Body"] as stream:
        require(
            response["VersionId"] == actual_version
            and stream.read(len(body) + 1) == body,
            f"Content mismatch: {key}",
        )
    return {"key": key, "version_id": actual_version, "sha256": digest(body)}


def put(s3, bucket, owner, key, body):
    try:
        response = s3.put_object(
            Bucket=bucket,
            Key=key,
            ExpectedBucketOwner=owner,
            Body=body,
            ContentType="application/json"
            if key.endswith(".json")
            else "application/octet-stream",
            ServerSideEncryption="AES256",
            IfNoneMatch="*",
            ChecksumSHA256=base64.b64encode(hashlib.sha256(body).digest()).decode(),
        )
    except ClientError as exc:
        if exc.response["ResponseMetadata"]["HTTPStatusCode"] != 412:
            raise
        return inspect_object(s3, bucket, owner, key, body)

    version = response.get("VersionId")
    require(version not in (None, "", "null"), f"Missing S3 version: {key}")
    return inspect_object(s3, bucket, owner, key, body, version)


def runtime(bucket, owner, execution_id, ref, revision=REVISION):
    from pipelines.common.glue_runtime import parse_runtime

    return parse_runtime(
        "silver",
        {
            "JOB_NAME": JOB,
            "bucket": bucket,
            "bucket-owner": owner,
            "execution-id": execution_id,
            "etl-control-table": SILVER,
            "input-manifest-key": ref["key"],
            "input-manifest-version-id": ref["version_id"],
            "input-manifest-sha256": ref["sha256"],
            "artifact-revision": revision,
        },
    )


def verify_sources(session, cfg, historical_key, expected_bronze):
    from pipelines.silver.bronze_reader import read_bronze_control
    from pipelines.silver.historical_inventory import validate_inventory
    from pipelines.silver.input_loader import load_silver_inputs
    from pipelines.silver.invoker import require_empty_quarantine
    from pipelines.silver.source_binding import require_publication_reference

    inputs = load_silver_inputs(
        session.client("s3"),
        cfg,
        historical_inventory_key=historical_key,
    )
    validate_inventory(inputs["bronze_manifests"]["historical"])
    require_empty_quarantine(inputs["quarantine_authorization"])
    table = session.resource("dynamodb").Table(BRONZE)
    for batch, ref in expected_bronze.items():
        require(inputs["input_manifest"]["sources"][batch] == ref, "Bronze ref drift")
        item = read_bronze_control(table, f"lote_{batch}", cfg.bucket, cfg.bucket_owner)
        require_publication_reference(item, ref)


def publish_inputs(
    session, root, work, bucket, owner, execution_id, previous, revision
):
    from pipelines.silver.historical_inventory import validate_inventory
    from pipelines.silver.input_contract import validate_silver_input
    from pipelines.silver.invoker import require_empty_quarantine

    require_empty_quarantine(load(work / "quarantine-empty.json"))
    historical = work / "historical-inventory.json"
    validate_inventory(load(historical))
    hist_body = historical.read_bytes()
    require(
        digest(hist_body) == INVENTORY_SHA256,
        "Historical inventory differs from the approved release",
    )
    require(
        (work / "quarantine-empty.json").read_bytes()
        == artifact_path(root, "quarantine-empty.json").read_bytes(),
        "Quarantine differs from the approved release",
    )
    s3 = session.client("s3")
    check_bucket(s3, bucket, owner)
    original = load(previous)
    if revision != REVISION:
        require(
            all(
                item["key"].startswith(f"artifacts/silver/{REVISION}/")
                for item in original["artifacts"].values()
            )
            and set(original["artifacts"]) == set(ARTIFACTS),
            "Use the verified previous attempt receipts",
        )
    hist = original["historical"]
    require(
        (original["bucket"], original["owner"]) == (bucket, owner)
        and hist["key"] == INVENTORY_KEY
        and hist["sha256"] == INVENTORY_SHA256
        and hist["version_id"] not in (None, "", "null"),
        "Invalid historical receipt from the original release",
    )
    require(
        inspect_object(s3, bucket, owner, INVENTORY_KEY, hist_body, hist["version_id"])
        == hist,
        "Historical inventory differs from the original publication",
    )
    refs = {
        name: put(
            s3,
            bucket,
            owner,
            artifact_key(name, revision),
            artifact_path(root, name).read_bytes(),
        )
        for name in ARTIFACTS
    }
    quarantine = put(
        s3,
        bucket,
        owner,
        f"manifests/authorizations/silver-empty-{revision}.json",
        artifact_path(root, "quarantine-empty.json").read_bytes(),
    )
    bronze = load(work / "bronze-input-references.json")
    manifest = validate_silver_input(
        {
            "schema_version": "1.0.0",
            "stage": "silver-input",
            "sources": {
                "historical": {f"manifest_{k}": v for k, v in hist.items()},
                **bronze,
            },
            "quarantine_authorization": quarantine,
        }
    )
    body = json_bytes(manifest)
    save(work / "silver-input.json", body)
    ref = put(s3, bucket, owner, f"manifests/silver-input/{digest(body)}.json", body)
    verify_sources(
        session,
        runtime(bucket, owner, execution_id, ref, revision),
        hist["key"],
        bronze,
    )
    save(
        work / "input-receipts.json",
        json_bytes(
            {
                "bucket": bucket,
                "owner": owner,
                "historical": hist,
                "quarantine": quarantine,
                "input": ref,
                "artifacts": refs,
                **(
                    {"revision": revision, "execution_id": execution_id}
                    if revision != REVISION
                    else {}
                ),
            }
        ),
    )


def activation(refs, config, revision, specifications):
    from pipelines.bronze.incremental_manifest import validate_version_id

    require(refs["historical"]["key"] == INVENTORY_KEY, "Unexpected inventory receipt")
    versions = {"revision": revision}
    for kind, filename in (
        ("script", "ceiba_silver_job.py"),
        ("zip", "ceiba_silver_lib.zip"),
    ):
        receipt = refs["artifacts"][filename]
        require(
            receipt["key"] == artifact_key(filename, revision)
            and receipt["sha256"] == specifications[filename][1],
            f"Unexpected artifact receipt: {filename}",
        )
        validate_version_id(receipt["version_id"])
        versions[f"{kind}_version_id"] = receipt["version_id"]
        if revision != REVISION:
            versions[f"{kind}_sha256"] = specifications[filename][1]
    save(config, json_bytes({"silver_release_versions": versions}))


def timeout_control(store):
    return store.read("CURRENT", "LOCK", TIMEOUT_RECORD)


def require_timeout_control(records):
    lock, run = records["LOCK"], records[TIMEOUT_RECORD]
    require(
        records["CURRENT"] is None
        and lock is not None
        and lock["owner_token"] == TIMEOUT_EXECUTION
        and lock["fencing_token"] == 1
        and lock["active_fingerprint"] == TIMEOUT_RECORD.removeprefix("RUN#")
        and run is not None
        and run["status"] == "IN_PROGRESS"
        and run["owner_token"] == TIMEOUT_EXECUTION
        and run["fencing_token"] == 1
        and run["attempt"] == 1
        and run["expected_generation"] == 0
        and not run.get("output_manifest"),
        "Silver control differs from the timed-out first generation",
    )


def inspect_timeout(session, bucket, owner):
    from pipelines.common.control_store import ControlStore

    job = session.client("glue").get_job_run(
        JobName=JOB, RunId=TIMEOUT_RUN, PredecessorsIncluded=False
    )["JobRun"]
    require(
        job["JobRunState"] == "TIMEOUT"
        and job.get("Arguments", {}).get("--execution_id") == TIMEOUT_EXECUTION,
        "Glue did not confirm the previous timed-out execution",
    )
    store = ControlStore(session.client("dynamodb"), SILVER)
    records = timeout_control(store)
    require_timeout_control(records)
    observed = datetime.now(UTC)
    lease = int(records["LOCK"]["lease_until"])
    result = {
        "job_state": job["JobRunState"],
        "execution_seconds": job["ExecutionTime"],
        "dpu_seconds": job["DPUSeconds"],
        "observed_utc": observed.isoformat(),
        "lease_until": lease,
        "lease_until_utc": datetime.fromtimestamp(lease, UTC).isoformat(),
        "lease_expired": lease <= observed.timestamp(),
        "lock_fencing": int(records["LOCK"]["fencing_token"]),
        "run_state": records[TIMEOUT_RECORD]["status"],
        "expected_generation": int(records[TIMEOUT_RECORD]["expected_generation"]),
        "current": None,
    }

    s3 = session.client("s3")
    for key in ("silver/_staging", "silver/runs"):
        arguments = {
            "Bucket": bucket,
            "ExpectedBucketOwner": owner,
            "Prefix": f"{key}/execution_id={TIMEOUT_EXECUTION}/",
        }
        objects = [
            obj
            for page in s3.get_paginator("list_objects_v2").paginate(**arguments)
            for obj in page.get("Contents", [])
        ]
        pages = list(s3.get_paginator("list_object_versions").paginate(**arguments))
        result[key] = {
            "objects": len(objects),
            "bytes": sum(obj["Size"] for obj in objects),
            "versions": sum(len(page.get("Versions", [])) for page in pages),
            "delete_markers": sum(len(page.get("DeleteMarkers", [])) for page in pages),
            "manifest_versions": sum(
                obj["Key"].endswith("/_published.json")
                for page in pages
                for obj in page.get("Versions", [])
            ),
        }
    print(json.dumps(result, indent=2))
    staging, output = result["silver/_staging"], result["silver/runs"]
    require(
        (
            staging["objects"],
            staging["bytes"],
            staging["versions"],
            staging["delete_markers"],
        )
        == (61, 430483588, 61, 0)
        and not any(output.values()),
        "Reconcile Silver staging and output before recovery",
    )
    require(result["lease_expired"], "Silver lease is active")


def read_current(session, *, recovery=False):
    from pipelines.common.control_store import ControlStore

    store = ControlStore(session.client("dynamodb"), SILVER)
    records = timeout_control(store) if recovery else store.read("CURRENT", "LOCK")
    if recovery:
        require_timeout_control(records)
    lock = records["LOCK"]
    require(
        lock is None or lock["lease_until"] <= time.time(), "Silver lease is active"
    )
    current = records["CURRENT"]
    if current is None:
        return 0, None
    published_run(store, current)
    return int(current["generation"]), current["fingerprint"]


def published_run(store, current):
    run_id = f"RUN#{current['fingerprint']}"
    records = store.read("CURRENT", run_id)
    run = records[run_id]
    require(
        current == records["CURRENT"]
        and run is not None
        and run["status"] == "PUBLISHED"
        and run["fingerprint"] == current["fingerprint"]
        and run["generation"] == current["generation"]
        and run["output_manifest"] == current["output_manifest"],
        "CURRENT and the published RUN do not agree",
    )
    return run


def approval_document(cfg, predecessor_state, expires_at):
    from pipelines.common.publication_identity import (
        build_identity,
        publication_fingerprint,
    )

    require(
        type(expires_at) is int and expires_at > time.time(),
        "Approval expiry must be a future UTC timestamp",
    )
    generation, predecessor = predecessor_state
    identity = build_identity(
        cfg,
        expected_generation=generation,
        expected_predecessor=predecessor,
    )
    if cfg.artifact_revision != REVISION:
        require(
            f"RUN#{publication_fingerprint(identity)}" != TIMEOUT_RECORD,
            "Approval must identify a new publication fingerprint",
        )
    return {
        "schema_version": "1.0.0",
        "stage": "silver-release-approval",
        "job_name": JOB,
        "execution_id": cfg.execution_id,
        "bronze_control_table": BRONZE,
        "etl_control_table": SILVER,
        "identity": identity,
        "expires_at": expires_at,
    }


def draft_approval(session, work, cfg, expires_at):
    document = approval_document(
        cfg,
        read_current(session, recovery=cfg.artifact_revision != REVISION),
        expires_at,
    )
    save(work / f"approval-{cfg.execution_id}.json", json_bytes(document))


def approval_args(cfg, ref):
    return {
        "bronze_control_table": BRONZE,
        "approval_version_id": ref["version_id"],
        "approval_sha256": ref["sha256"],
    }


def publish_approval(session, work, cfg, approver):
    from pipelines.silver.invoker import verify_approval

    arn = session.client("sts").get_caller_identity()["Arn"]
    account = approver.split(":")[4]
    name = approver.rsplit("/", 1)[-1]
    require(
        arn.startswith(f"arn:aws:sts::{account}:assumed-role/{name}/"),
        "Use the configured separate approval role",
    )
    path = work / f"approval-{cfg.execution_id}.json"
    document = load(path)
    expected = approval_document(
        cfg,
        read_current(session, recovery=cfg.artifact_revision != REVISION),
        document.get("expires_at"),
    )
    require(document == expected, "Approval differs from the current invocation")
    s3 = session.client("s3")
    check_bucket(s3, cfg.bucket, cfg.bucket_owner)
    key = f"manifests/silver-approvals/{cfg.artifact_revision}/{cfg.execution_id}.json"
    ref = put(s3, cfg.bucket, cfg.bucket_owner, key, path.read_bytes())
    verify_approval(s3, cfg, approval_args(cfg, ref), cfg.artifact_revision)
    save(work / f"approval-receipt-{cfg.execution_id}.json", json_bytes(ref))


def protected_arguments(cfg, refs):
    def uri(key):
        return f"s3://{cfg.bucket}/{key}"

    revision = cfg.artifact_revision
    return {
        "--bucket": cfg.bucket,
        "--bucket_owner": cfg.bucket_owner,
        "--etl_control_table": SILVER,
        "--bronze_control_table": BRONZE,
        "--historical_inventory_key": refs["historical"]["key"],
        "--artifact_revision": revision,
        "--custom-logGroup-prefix": f"/aws-glue/jobs/{JOB}",
        "--scriptLocation": uri(artifact_key("ceiba_silver_job.py", revision)),
        "--extra-py-files": uri(artifact_key("ceiba_silver_lib.zip", revision)),
        "--TempDir": uri("artifacts/temp/silver/"),
        "--job-language": "python",
        "--job-bookmark-option": "job-bookmark-disable",
        "--enable-spark-ui": "true" if revision != REVISION else "false",
        **(
            {"--spark-event-logs-path": uri(event_prefix(revision))}
            if revision != REVISION
            else {}
        ),
        "--enable-s3-parquet-optimized-committer": "true",
    }


def attempt_policy(cfg):
    bucket_arn = f"arn:aws:s3:::{cfg.bucket}"
    staging = f"silver/_staging/execution_id={cfg.execution_id}"
    event_writes = (
        [f"{bucket_arn}/{event_prefix(cfg.artifact_revision)}*"]
        if cfg.artifact_revision != REVISION
        else []
    )
    return json.dumps(
        {
            "Version": "2012-10-17",
            "Statement": [
                {
                    "Effect": "Allow",
                    "Action": [
                        "s3:GetBucketLocation",
                        "s3:GetBucketVersioning",
                        "s3:ListBucket",
                        "s3:GetObject",
                        "s3:GetObjectVersion",
                        "s3:PutObject",
                        "s3:DeleteObject",
                        "s3:AbortMultipartUpload",
                        "s3:ListMultipartUploadParts",
                        "dynamodb:GetItem",
                        "dynamodb:PutItem",
                        "dynamodb:ConditionCheckItem",
                        "logs:CreateLogGroup",
                        "logs:CreateLogStream",
                        "logs:PutLogEvents",
                    ],
                    "Resource": [
                        bucket_arn,
                        f"{bucket_arn}/*",
                        f"arn:aws:dynamodb:{REGION}:{cfg.bucket_owner}:table/{BRONZE}",
                        f"arn:aws:dynamodb:{REGION}:{cfg.bucket_owner}:table/{SILVER}",
                        f"arn:aws:logs:{REGION}:{cfg.bucket_owner}:log-group:/aws-glue/jobs/{JOB}/*",
                    ],
                },
                {
                    "Effect": "Deny",
                    "Action": [
                        "s3:PutObject",
                        "s3:DeleteObject",
                        "s3:AbortMultipartUpload",
                    ],
                    "NotResource": [
                        f"{bucket_arn}/{cfg.output_prefix}*",
                        *(
                            f"{bucket_arn}/{staging}/lote={lot}/*"
                            for lot in ("historical", "01", "02")
                        ),
                        f"{bucket_arn}/artifacts/temp/silver/*",
                        *event_writes,
                    ],
                },
            ],
        },
        separators=(",", ":"),
    )


def start(session, root, work, cfg, refs):
    from pipelines.silver.glue_job import resolve_invocation
    from pipelines.silver.invoker import approval_reference, verify_approval

    s3 = session.client("s3")
    check_bucket(s3, cfg.bucket, cfg.bucket_owner)
    revision = cfg.artifact_revision
    for name in ARTIFACTS:
        inspect_object(
            s3,
            cfg.bucket,
            cfg.bucket_owner,
            artifact_key(name, revision),
            artifact_path(root, name).read_bytes(),
            refs["artifacts"][name]["version_id"],
        )
    verify_sources(
        session,
        cfg,
        INVENTORY_KEY,
        load(work / "bronze-input-references.json"),
    )

    ref = load(work / f"approval-receipt-{cfg.execution_id}.json")
    extra_args = approval_args(cfg, ref)
    require(
        ref == approval_reference(cfg, extra_args, revision),
        "Approval receipt key mismatch",
    )
    identity = verify_approval(s3, cfg, extra_args, revision)
    generation, predecessor = read_current(session, recovery=revision != REVISION)
    require(
        (generation, predecessor)
        == (
            identity["expected_generation"],
            identity["expected_predecessor"],
        ),
        "CURRENT changed since approval",
    )

    glue = session.client("glue", config=Config(retries={"total_max_attempts": 1}))
    job = glue.get_job(JobName=JOB)["Job"]
    protected = protected_arguments(cfg, refs)
    require(
        job["NonOverridableArguments"] == protected
        and not job.get("DefaultArguments")
        and job["Role"] == f"arn:aws:iam::{cfg.bucket_owner}:role/{JOB}-role"
        and job["Command"]
        == {
            "Name": "glueetl",
            "PythonVersion": "3",
            "ScriptLocation": protected["--scriptLocation"],
        }
        and job["GlueVersion"] == "5.0"
        and job["WorkerType"] == "G.1X"
        and job["NumberOfWorkers"] == (4 if revision != REVISION else 2)
        and job["Timeout"] == (30 if revision != REVISION else 15)
        and job["MaxRetries"] == 0
        and job["ExecutionProperty"]["MaxConcurrentRuns"] == 1
        and job["ExecutionClass"] == "STANDARD"
        and not job.get("JobRunQueuingEnabled")
        and not job.get("SecurityConfiguration")
        and not job.get("Connections", {}).get("Connections"),
        "Effective Glue configuration differs from the reviewed release",
    )

    args = {
        "--execution_id": cfg.execution_id,
        "--input_manifest_key": cfg.manifest_key,
        "--input_manifest_version_id": cfg.manifest_version_id,
        "--input_manifest_sha256": cfg.manifest_sha256,
        "--approval_version_id": ref["version_id"],
        "--approval_sha256": ref["sha256"],
    }
    merged = {**protected, **args, "--JOB_NAME": JOB}
    parsed, _ = resolve_invocation(
        ["job.py", *(f"{key}={val}" for key, val in merged.items())],
        lambda _, names: {name: merged[f"--{name}"] for name in names},
    )
    require(cfg == parsed, "Runtime arguments differ from the approved attempt")
    for page in glue.get_paginator("get_job_runs").paginate(JobName=JOB):
        require(
            all(
                (run.get("Arguments") or {}).get("--execution_id") != cfg.execution_id
                for run in page["JobRuns"]
            ),
            "Glue already received this execution ID",
        )
    result = glue.start_job_run(
        JobName=JOB,
        Arguments=args,
        ExecutionRoleSessionPolicy=attempt_policy(cfg),
    )
    run_id = result["JobRunId"]
    save(work / f"glue-run-{cfg.execution_id}.json", json_bytes({"job_run_id": run_id}))
    print(run_id)


def verify_output(session, work, cfg):
    from pipelines.common.control_store import ControlStore
    from pipelines.silver.input_loader import read_reference

    run_receipt = load(work / f"glue-run-{cfg.execution_id}.json")
    response = session.client("glue").get_job_run(
        JobName=JOB, RunId=run_receipt["job_run_id"], PredecessorsIncluded=False
    )["JobRun"]
    require(response["JobRunState"] == "SUCCEEDED", f"Glue: {response['JobRunState']}")
    store = ControlStore(session.client("dynamodb"), SILVER)
    current = store.read("CURRENT")["CURRENT"]
    require(current is not None, "Silver did not publish a CURRENT record")
    run = published_run(store, current)
    ref = current["output_manifest"]
    if cfg.artifact_revision != REVISION:
        lock = store.read("LOCK")["LOCK"]
        require(
            lock is not None
            and lock["fencing_token"] == run["fencing_token"] == 2
            and lock["owner_token"] == ""
            and lock["lease_until"] == 0
            and current["generation"] == 1,
            "Unexpected Silver fencing state after publication",
        )
    require(
        run["owner_token"] == cfg.execution_id
        and ref["manifest_key"] == f"{cfg.output_prefix}_published.json",
        "CURRENT does not refer to the requested attempt",
    )
    body = read_reference(
        session.client("s3"), cfg, *(ref[field] for field in REF_FIELDS)
    )
    require(
        body["execution_id"] == cfg.execution_id
        and body["fingerprint"] == current["fingerprint"]
        and body["generation"] == current["generation"]
        and body["identity"] == run["identity"],
        "Published manifest disagrees with the control table",
    )
    print(
        json.dumps(
            {
                "status": "PUBLISHED",
                "generation": body["generation"],
                "fingerprint": body["fingerprint"],
                "fencing_token": int(run["fencing_token"]),
                "rows": body["total_rows"],
                "tables": len(body["tables"]),
                "files": sum(len(t["objects"]) for t in body["tables"]),
            }
        )
    )


def verify_bucket_arguments(bucket, owner):
    require(
        owner
        and len(owner) == 12
        and owner.isascii()
        and owner.isdigit()
        and bucket == f"ceiba-retail-lakehouse-dev-{owner}",
        "Unexpected Ceiba development bucket or owner",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command",
        choices=(
            "prepare",
            "build-bootstrap",
            "publish-inputs",
            "activation",
            "protect",
            "inspect-timeout",
            "draft-approval",
            "publish-approval",
            "start",
            "verify-output",
        ),
    )
    parser.add_argument("--release", type=Path)
    parser.add_argument("--revision")
    parser.add_argument("--work", type=Path)
    parser.add_argument("--candidate", type=Path)
    parser.add_argument("--base-release", type=Path)
    parser.add_argument("--previous-receipts", type=Path)
    parser.add_argument("--profile")
    parser.add_argument("--bucket")
    parser.add_argument("--owner")
    parser.add_argument("--execution-id")
    parser.add_argument("--approver")
    parser.add_argument("--expires-at", type=int)
    parser.add_argument("--terraform-config", type=Path)
    parser.add_argument("--authorized-write", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    if args.command == "inspect-timeout":
        require(args.profile, "Provide the AWS read profile")
        verify_bucket_arguments(args.bucket, args.owner)
        inspect_timeout(
            boto3.Session(profile_name=args.profile, region_name=REGION),
            args.bucket,
            args.owner,
        )
        return
    revision = args.revision or REVISION
    if args.revision is not None:
        require_candidate_revision(revision)
    if args.command == "protect":
        require(
            args.revision and args.terraform_config,
            "Provide a commit and Terraform config path",
        )
        save(args.terraform_config, json_bytes({"silver_candidate_revision": revision}))
        return
    require(args.work and args.release, "Provide release and work directories")
    args.work.mkdir(mode=0o700, parents=True, exist_ok=True)
    if args.command == "build-bootstrap":
        require(
            args.base_release is not None and args.revision is None,
            "Provide the original release directory",
        )
        build_bootstrap(args.release, args.base_release)
        print(REVISION)
        return
    specifications = check_release(args.release, revision)
    if args.command == "prepare":
        prepare(args.release, args.work, args.candidate)
        return
    if args.command == "activation" and revision == REVISION:
        require(args.terraform_config, "Provide the Silver Terraform config path")
        activation(
            load(args.work / "input-receipts.json"),
            args.terraform_config,
            revision,
            specifications,
        )
        return
    if args.command in {"publish-inputs", "publish-approval", "start"}:
        require(args.authorized_write, "AWS write requires --authorized-write")
    require(args.execution_id, "Provide the execution ID")
    from pipelines.common.publication_identity import require_hex

    require_hex(args.execution_id, 32, "execution ID")
    if revision != REVISION:
        require(
            args.execution_id not in {FIRST_EXECUTION, TIMEOUT_EXECUTION},
            "Use a new execution ID",
        )
    if args.command != "activation":
        require(args.profile, "Provide the AWS profile")
        session = boto3.Session(profile_name=args.profile, region_name=REGION)
    if args.command == "publish-inputs":
        require(args.previous_receipts is not None, "Provide original input receipts")
        verify_bucket_arguments(args.bucket, args.owner)
        publish_inputs(
            session,
            args.release,
            args.work,
            args.bucket,
            args.owner,
            args.execution_id,
            args.previous_receipts,
            revision,
        )
        return

    receipts = load(args.work / "input-receipts.json")
    if revision != REVISION:
        require(
            receipts.get("revision") == revision
            and receipts.get("execution_id") == args.execution_id,
            "Input receipts belong to a different release or execution",
        )
    if args.command == "activation":
        require(args.terraform_config, "Provide the Silver Terraform config path")
        activation(receipts, args.terraform_config, revision, specifications)
        return
    cfg = runtime(
        receipts["bucket"],
        receipts["owner"],
        args.execution_id,
        receipts["input"],
        revision,
    )
    if args.command in {"draft-approval", "publish-approval"}:
        verify_sources(
            session,
            cfg,
            INVENTORY_KEY,
            load(args.work / "bronze-input-references.json"),
        )
    if args.command == "draft-approval":
        require(args.expires_at is not None, "Provide an approved UTC expiry")
        draft_approval(session, args.work, cfg, args.expires_at)
    elif args.command == "publish-approval":
        require(
            args.approver and args.approver.startswith("arn:aws:iam::"),
            "Provide configured approval role ARN",
        )
        publish_approval(session, args.work, cfg, args.approver)
    elif args.command == "start":
        start(session, args.release, args.work, cfg, receipts)
    else:
        verify_output(session, args.work, cfg)


if __name__ == "__main__":
    main()
