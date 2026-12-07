"""Attach physical Gold to the committed legacy generation without DW writes."""

import hashlib

from psycopg.pq import TransactionStatus

from pipelines.common.versioned_output import put_manifest
from pipelines.gold.differential import verify_snapshot
from pipelines.gold.execution import read_pointer
from pipelines.gold.materialization import PHYSICAL_VERSION, run_prefix, verify_physical
from pipelines.gold.publication import acquire_publication_lock
from pipelines.gold.publication_manifest import check_pointer, read_gold, read_version
from pipelines.silver.execution import canonical_json

BACKFILL_FILE = "_physical_v1.json"


def backfill_key(original):
    return run_prefix(original["execution_id"]) + BACKFILL_FILE


def validate_backfill(body, original, reference):
    fields = (
        "stage",
        "identity",
        "fingerprint",
        "generation",
        "silver_generation",
        "silver_fingerprint",
        "row_counts",
    )
    if (
        original["schema_version"] != "1.0.0"
        or original["generation"] != 1
        or body["kind"] != "generation_1_backfill"
        or body["original_publication"] != reference
        or body["execution_id"] == original["execution_id"]
        or any(body[field] != original[field] for field in fields)
    ):
        raise ValueError("Backfill does not match the official Gold publication")


def read_backfill(s3, config, original, reference):
    key = backfill_key(original)
    common = {"Bucket": config.bucket, "ExpectedBucketOwner": config.bucket_owner}
    listed = s3.list_objects_v2(**common, Prefix=key, MaxKeys=1)
    if not any(entry["Key"] == key for entry in listed.get("Contents", [])):
        return None
    head = s3.head_object(**common, Key=key)
    supplemental = {
        "manifest_key": key,
        "manifest_version_id": head["VersionId"],
        "manifest_sha256": head["Metadata"]["sha256"],
    }
    body = read_version(s3, config, supplemental)
    validate_backfill(body, original, reference)
    verify_physical(s3, config, body)
    return supplemental


def backfill_generation_one(
    connection,
    s3,
    config,
    control,
    approved,
    read,
    transform,
    verify,
    materialize,
    check_silver,
):
    if connection.info.transaction_status != TransactionStatus.IDLE:
        raise ValueError("Expected an idle database connection")
    with connection.transaction(), connection.cursor() as cursor:
        cursor.execute("SET LOCAL TIME ZONE 'UTC'")
        cursor.execute("SET LOCAL lock_timeout = '10s'")
        acquire_publication_lock(cursor)
        current, original = read_gold(s3, config, control.store, approved)
        historical = original["identity"]
        if (
            original["generation"] != 1
            or original["schema_version"] != "1.0.0"
            or config.execution_id == original["execution_id"]
            or any(
                historical[field] != control.identity[field]
                for field in ("input_manifest", "gold")
            )
        ):
            raise ValueError(
                "Gold generation 1 backfill inputs differ from the receipt"
            )

        def check_bindings():
            latest, manifest = read_gold(s3, config, control.store, approved)
            if (latest, manifest) != (current, original):
                raise ValueError("Official Gold publication changed during backfill")
            check_pointer(read_pointer(cursor), latest, manifest)
            silver = check_silver()
            if (
                silver["generation"] != original["silver_generation"]
                or silver["fingerprint"] != original["silver_fingerprint"]
            ):
                raise ValueError("Silver publication differs from the Gold receipt")

        check_bindings()
        stored = read_backfill(s3, config, original, approved)
        if stored is not None:
            check_bindings()
            return {"status": "ALREADY_PUBLISHED", "supplemental_manifest": stored}

        _, tables = read()
        binding = {
            "generation": original["generation"],
            "fingerprint": original["fingerprint"],
            "silver_reference": {
                f"manifest_{field}": historical["input_manifest"][field]
                for field in ("key", "version_id", "sha256")
            },
        }
        gold, reports = materialize(transform(tables), binding, check_bindings)
        counts = verify_snapshot(cursor, gold)
        body = {
            **original,
            **binding,
            "schema_version": PHYSICAL_VERSION,
            "kind": "generation_1_backfill",
            "equivalence": "business_keys",
            "original_publication": approved,
            "execution_id": config.execution_id,
            "tables": reports,
        }
        del body["changes"]
        if counts != original["row_counts"]:
            raise ValueError(
                "Gold backfill row counts differ from the official receipt"
            )
        verify()
        verify_physical(s3, config, body)
        check_bindings()
        payload = canonical_json(body)
        stored = put_manifest(
            s3,
            config,
            backfill_key(original),
            payload,
            metadata={"sha256": hashlib.sha256(payload).hexdigest()},
        )
        if read_backfill(s3, config, original, approved) != stored:
            raise ValueError("Gold backfill manifest changed")
        check_bindings()
        return {"status": "PUBLISHED", "supplemental_manifest": stored}
