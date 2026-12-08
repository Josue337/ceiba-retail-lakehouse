"""Publish verified Gold snapshots and recover PostgreSQL/DynamoDB handoffs."""

import hashlib
from functools import partial
from os import fsync, link
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import UUID

from psycopg.pq import TransactionStatus
from psycopg.types.json import Jsonb

from pipelines.gold.differential import WAREHOUSE_MODEL_VERSION, load_snapshot
from pipelines.gold.materialization import PHYSICAL_VERSION
from pipelines.gold.publication import acquire_publication_lock, record_publication
from pipelines.silver.execution import (
    canonical_json,
    read_local_publication,
    verify_local_inventory,
)


def refresh_monthly(cursor, generation, fingerprint, *, advancing):
    """Enforce the 016 result contract within the caller's Gold transaction."""
    cursor.execute(
        "SELECT dw_product_monthly.refresh_generation(%s::bigint, %s::text)",
        (generation, fingerprint),
    )
    result = cursor.fetchone()[0]
    statuses = ("incremental", "rebuilt") if advancing else ("already_current",)
    if (
        not isinstance(result, dict)
        or result.get("status") not in statuses
        or type(result.get("generation")) is not int
        or result["generation"] != generation
        or type(result.get("rows")) is not int
        or result["rows"] < 0
        or type(result.get("months_rebuilt")) is not int
        or result["months_rebuilt"] < 0
        or (not advancing and result["months_rebuilt"] != 0)
    ):
        raise ValueError("Unexpected monthly aggregate generation or refresh result")


def read_pointer(cursor):
    cursor.execute("""
        SELECT generation, silver_generation, silver_fingerprint, source_fingerprint,
               receipt_owner, manifest_reference, manifest_body
        FROM dw.etl_gold_current
        WHERE singleton
    """)
    return cursor.fetchone()


def update_pointer(cursor, generation, silver, control, reference, body):
    cursor.execute(
        """
        INSERT INTO dw.etl_gold_current (
            generation, silver_generation, silver_fingerprint,
            source_fingerprint, receipt_owner, manifest_reference, manifest_body
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (singleton) DO UPDATE SET
            generation = EXCLUDED.generation,
            silver_generation = EXCLUDED.silver_generation,
            silver_fingerprint = EXCLUDED.silver_fingerprint,
            source_fingerprint = EXCLUDED.source_fingerprint,
            receipt_owner = EXCLUDED.receipt_owner,
            manifest_reference = EXCLUDED.manifest_reference,
            manifest_body = EXCLUDED.manifest_body
    """,
        (
            generation,
            silver["generation"],
            silver["fingerprint"],
            control.fingerprint,
            control.owner,
            Jsonb(reference),
            Jsonb(body),
        ),
    )


def publish_gold(
    connection,
    control,
    read_source,
    transform,
    verify_source,
    save_receipt,
    *,
    materialize=None,
    verify_output=None,
    monthly_aggregates_version=None,
):
    """Commit data and its recovery receipt together, then advance DynamoDB."""
    if control.stage != "gold":
        raise ValueError("Expected Gold control")
    if control.identity["gold"]["warehouse_model_version"] != WAREHOUSE_MODEL_VERSION:
        raise ValueError("Unsupported warehouse storage model")
    if connection.info.transaction_status != TransactionStatus.IDLE:
        raise ValueError("Expected an idle database connection")

    if (materialize is None) != (verify_output is None):
        raise ValueError("Gold materialization and verification must be paired")
    if monthly_aggregates_version not in (None, "016"):
        raise ValueError("Unsupported Gold monthly aggregate integration version")
    monthly_enabled = monthly_aggregates_version is not None

    claim = control.claim()
    if claim["status"] == "ALREADY_PUBLISHED":
        record = claim["run"]
        with connection.transaction(), connection.cursor() as cursor:
            if monthly_enabled:
                cursor.execute("SET LOCAL lock_timeout = '10s'")
                acquire_publication_lock(cursor)
            pointer = read_pointer(cursor)
            if (
                pointer is None
                or pointer[0] != record["generation"]
                or pointer[3] != control.fingerprint
                or any(
                    pointer[5][field] != record["output_manifest"][field]
                    for field in ("manifest_key", "manifest_sha256")
                )
            ):
                raise ValueError("PostgreSQL and DynamoDB current publications differ")
            if monthly_enabled:
                refresh_monthly(cursor, pointer[0], pointer[3], advancing=False)
        if verify_output is not None:
            verify_output(pointer[5], pointer[6], record["output_manifest"])
        return claim
    if claim["status"] != "CLAIMED":
        return claim
    token = claim["fencing_token"]

    # A failure anywhere before confirmed completion leaves the lease recoverable.
    # In particular, a connection failure during commit has an unknown outcome.
    with connection.transaction(), connection.cursor() as cursor:
        cursor.execute("SET LOCAL TIME ZONE 'UTC'")
        cursor.execute("SET LOCAL lock_timeout = '10s'")
        acquire_publication_lock(cursor)
        control.renew(token)
        pointer = read_pointer(cursor)
        predecessor = control.identity["expected_predecessor"]
        generation = control.identity["expected_generation"] + 1

        if pointer is not None and pointer[3] == control.fingerprint:
            if pointer[0] != generation:
                raise ValueError("Gold recovery generation mismatch")
            receipt_owner, reference, body = pointer[4:]
            if monthly_enabled:
                refresh_monthly(
                    cursor, generation, control.fingerprint, advancing=False
                )
            status = "RECOVERED"
        else:
            if pointer is None:
                if predecessor is not None:
                    raise ValueError("Missing PostgreSQL predecessor")
                cursor.execute("SELECT EXISTS (SELECT FROM dw.etl_publicaciones)")
                if cursor.fetchone()[0]:
                    raise ValueError(
                        "Existing warehouse requires a reviewed pointer migration"
                    )
                if monthly_enabled:
                    raise ValueError(
                        "Initialize monthly aggregates on committed Gold first"
                    )
            elif pointer[3] != predecessor or pointer[0] != generation - 1:
                raise ValueError("PostgreSQL and DynamoDB predecessors differ")

            silver, tables = read_source()
            if pointer is not None and silver["generation"] <= pointer[1]:
                raise ValueError("Stale Silver publication")
            gold = transform(tables)
            physical = {}
            if materialize is not None:
                silver_reference = {
                    f"manifest_{field}": control.identity["input_manifest"][field]
                    for field in ("key", "version_id", "sha256")
                }
                gold, reports = materialize(
                    gold,
                    {
                        "silver_reference": silver_reference,
                        "generation": generation,
                        "fingerprint": control.fingerprint,
                    },
                    partial(control.renew, token),
                )
                physical = {
                    "schema_version": PHYSICAL_VERSION,
                    "tables": reports,
                    "silver_reference": silver_reference,
                    "equivalence": "business_keys",
                }
            if monthly_enabled:
                # Reject an uninitialized or inconsistent predecessor before DW writes.
                refresh_monthly(cursor, pointer[0], pointer[3], advancing=False)
            counts, changes = load_snapshot(cursor, gold)
            verify_source()
            receipt_owner = control.owner
            body = {
                "schema_version": "1.0.0",
                "stage": "gold",
                "identity": control.identity,
                "fingerprint": control.fingerprint,
                "execution_id": receipt_owner,
                "generation": generation,
                "silver_generation": silver["generation"],
                "silver_fingerprint": silver["fingerprint"],
                "row_counts": counts,
                "changes": changes,
                **physical,
            }
            digest = hashlib.sha256(canonical_json(body)).hexdigest()
            key = f"gold/runs/execution_id={receipt_owner}/_published.json"
            reference = {
                "manifest_key": key,
                "manifest_version_id": digest,
                "manifest_sha256": digest,
            }
            if verify_output is not None:
                verify_output(reference, body)
            record_publication(cursor, UUID(receipt_owner), control.fingerprint, counts)
            update_pointer(cursor, generation, silver, control, reference, body)
            if monthly_enabled:
                refresh_monthly(cursor, generation, control.fingerprint, advancing=True)
            status = "PUBLISHED"
        control.renew(token)

    if status == "RECOVERED" and verify_output is not None:
        verify_output(reference, body)
    stored = save_receipt(reference, body)
    if (
        stored["manifest_key"] != reference["manifest_key"]
        or stored["manifest_sha256"] != reference["manifest_sha256"]
    ):
        raise ValueError("Gold receipt reference mismatch")
    if verify_output is not None:
        verify_output(reference, body, stored)
    current = control.complete(token, stored, recovery_owner=receipt_owner)
    return {"status": status, "current": current, **body}


def local_receipt(destination, reference, body):
    payload = canonical_json(body)
    digest = hashlib.sha256(payload).hexdigest()
    if (
        digest != reference["manifest_sha256"]
        or digest != reference["manifest_version_id"]
    ):
        raise ValueError("PostgreSQL Gold receipt integrity mismatch")
    directory = Path(destination) / body["execution_id"]
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "_published.json"
    with NamedTemporaryFile(dir=directory) as stream:
        stream.write(payload)
        stream.flush()
        fsync(stream.fileno())
        try:
            link(stream.name, path)
        except FileExistsError:
            if path.is_symlink() or path.read_bytes() != payload:
                raise ValueError("Gold receipt collision") from None
    return reference


def publish_local_gold(
    spark,
    connection,
    silver_root,
    silver_store,
    control,
    secret,
    destination,
    *,
    monthly_aggregates_version=None,
):
    """Exercise the bridge against a local warehouse and synthetic Silver."""
    from pipelines.gold.pipeline import transform_gold

    host = connection.info.host
    if host not in {"127.0.0.1", "::1"} and not host.startswith("/"):
        raise ValueError("Synthetic publication requires local PostgreSQL")

    expected = control.identity["input_manifest"]
    reference = {
        f"manifest_{field}": expected[field]
        for field in ("key", "version_id", "sha256")
    }

    def verify():
        current = silver_store.read("CURRENT")["CURRENT"]
        if current is None or current["output_manifest"] != reference:
            raise ValueError("Silver predecessor changed")
        verify_local_inventory(silver_root, reference)

    def read():
        verify()
        return read_local_publication(spark, silver_root, silver_store)

    return publish_gold(
        connection,
        control,
        read,
        partial(
            transform_gold,
            spark,
            secret=secret,
            timestamp_basis=control.identity["gold"]["timestamp_basis"],
        ),
        verify,
        partial(local_receipt, destination),
        monthly_aggregates_version=monthly_aggregates_version,
    )
