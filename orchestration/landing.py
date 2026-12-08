"""Validate an independently approved September reception and publish Landing."""

import hashlib
import json
import time
from os import environ

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from pipelines.bronze.incremental_manifest import validate_version_id
from pipelines.bronze.incremental_reader import read_versioned_object
from pipelines.common.manifest import reject_duplicate_keys, reject_nonfinite
from pipelines.common.publication_identity import require_hex
from pipelines.ingestion.incremental_publication import Destination, publish
from pipelines.ingestion.incremental_source import (
    BRONZE_SCHEMA,
    Batch,
    IngestionError,
    Source,
    canonical_json,
    digest,
    september_authorization,
    september_effective_contract,
)
from pipelines.ingestion.september_contract import (
    MAX_SOURCE_BYTES,
    SEPTEMBER,
    SEPTEMBER_CONTRACT,
    SEPTEMBER_VERSION,
    convert_rows,
    regional_rows,
    validate_profile,
)

ROOT = "manifests/september-workflow"
FILES = SEPTEMBER_CONTRACT["files"]
MAX_GATE_BYTES = 64 * 1024
CLIENT = Config(connect_timeout=5, read_timeout=45, retries={"total_max_attempts": 1})


def exact(value, fields):
    if not isinstance(value, dict) or value.keys() != set(fields.split()):
        raise ValueError("Unexpected workflow fields")
    return value


def gate_path(execution, stage):
    return f"{ROOT}/{require_hex(execution, 32, 'workflow name')}/{stage}.json"


def gate_document(raw, execution, revision, stage, fields, *, now):
    doc = json.loads(
        raw, object_pairs_hook=reject_duplicate_keys, parse_constant=reject_nonfinite
    )
    exact(doc, f"execution revision stage expires_at {fields}")
    if (
        (doc["execution"], doc["revision"], doc["stage"])
        != (execution, revision, stage)
        or type(doc["expires_at"]) is not int
        or not now < doc["expires_at"] <= now + 10_800
    ):
        raise ValueError("Invalid or expired workflow approval")
    return doc


def ingest(s3, table, destination, revision, execution, request, *, now=None):
    ref = exact(
        exact(request, "authorization")["authorization"], "key version_id sha256"
    )
    if ref["key"] != gate_path(execution, "start"):
        raise ValueError("Invalid start approval path")
    raw = read_versioned_object(
        s3,
        bucket=destination.bucket,
        owner=destination.owner,
        **ref,
        max_bytes=MAX_GATE_BYTES,
    )
    approval = gate_document(
        raw,
        execution,
        revision,
        "start",
        "candidate versions reception launch_bronze",
        now=time.time() if now is None else now,
    )
    candidate = exact(
        approval["candidate"],
        "stage schema_version batch_id source_period contract_version contract_sha256"
        " files regional_profile",
    )
    if (
        candidate["batch_id"] != SEPTEMBER
        or type(approval["launch_bronze"]) is not bool
        or not isinstance(candidate["files"], list)
        or len(candidate["files"]) != len(FILES)
        or not isinstance(approval["versions"], dict)
        or set(approval["versions"]) != set(FILES)
    ):
        raise ValueError("Invalid September intake inventory")
    schema = json.loads(BRONZE_SCHEMA.read_bytes())
    reception = require_hex(approval["reception"], 32, "reception identifier")
    profile = validate_profile(candidate["regional_profile"])
    contract_hash = digest(canonical_json(september_effective_contract(schema)))
    if (
        candidate["stage"] != "landing-batch-authorization"
        or candidate["schema_version"] != "1.0.0"
        or candidate["source_period"] != SEPTEMBER_CONTRACT["source_period"]
        or candidate["contract_version"] != SEPTEMBER_VERSION
        or candidate["contract_sha256"] != contract_hash
    ):
        raise ValueError("September authorization uses a different contract")
    indexed = {}
    # Validate every reference before reading any source object.
    for item in candidate["files"]:
        exact(item, "name format encoding size_bytes records sha256")
        name = item["name"]
        if (
            name not in FILES
            or name in indexed
            or item["format"] != "csv"
            or item["encoding"] != profile["encoding"]
            or type(item["size_bytes"]) is not int
            or not 0 < item["size_bytes"] <= MAX_SOURCE_BYTES
            or type(item["records"]) is not int
            or item["records"] < 0
        ):
            raise ValueError("Invalid September source metadata")
        validate_version_id(approval["versions"][name])
        require_hex(item["sha256"], 64, "source digest")
        indexed[name] = item

    sources = []
    for name in sorted(FILES):
        item, spec = indexed[name], FILES[name]
        content = read_versioned_object(
            s3,
            bucket=destination.bucket,
            owner=destination.owner,
            key=f"reception/september/{reception}/{name}",
            version_id=approval["versions"][name],
            sha256=item["sha256"],
            expected_size=item["size_bytes"],
            max_bytes=MAX_SOURCE_BYTES,
        )
        count = sum(
            1
            for _ in convert_rows(
                regional_rows(content, name, profile),
                spec,
                schema[spec["table"]]["fields"],
                profile,
            )
        )
        if count != item["records"]:
            raise ValueError("September source count differs from approval")
        sources.append(
            Source(name, "csv", content, item["sha256"], count, {}, profile["encoding"])
        )
    batch = Batch(
        SEPTEMBER,
        SEPTEMBER_CONTRACT["source_period"],
        SEPTEMBER_VERSION,
        contract_hash,
        tuple(sources),
        profile,
    )
    if september_authorization(batch.identity()) != candidate:
        raise ValueError("September capture differs from approval")
    auth_digest = hashlib.sha256(canonical_json(candidate)).hexdigest()
    if now is None and approval["expires_at"] <= time.time():
        raise ValueError("Workflow approval expired during validation")
    result = publish(
        batch, destination, s3, table, approval_sha256=auth_digest, scoped_lookup=True
    )
    return {
        "landing": {
            field: result[field]
            for field in (
                "manifest_key",
                "manifest_version_id",
                "manifest_sha256",
            )
        },
        "batch_sha256": result["batch_sha256"],
        "authorization_sha256": auth_digest,
        "launch_bronze": approval["launch_bronze"],
    }


def handler(event, _context):
    try:
        exact(event, "execution request")
        s3 = boto3.client("s3", config=CLIENT)
        table = boto3.resource("dynamodb", config=CLIENT).Table(
            environ["LANDING_TABLE"]
        )
        destination = Destination(environ["BUCKET"], environ["BUCKET_OWNER"])
        return ingest(
            s3,
            table,
            destination,
            environ["REVISION"],
            event["execution"],
            event["request"],
        )
    except (
        ValueError,
        KeyError,
        TypeError,
        IngestionError,
        BotoCoreError,
        ClientError,
    ):
        raise RuntimeError(
            "September intake rejected or publication unavailable"
        ) from None
