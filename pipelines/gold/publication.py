"""Coordinate atomic warehouse publications."""

import hashlib
import json
import re
from uuid import uuid4

from psycopg.pq import TransactionStatus
from psycopg.types.json import Jsonb

from pipelines.gold.loader import (
    clear_staging,
    stage_gold,
)
from pipelines.gold.warehouse import replace_warehouse

WAREHOUSE_LOCK_ID = 2026120101


def source_fingerprint(identity):
    if not isinstance(identity, dict) or not identity:
        raise ValueError("Missing publication identity")

    payload = json.dumps(
        identity,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")

    return hashlib.sha256(payload).hexdigest()


def acquire_publication_lock(cursor):
    cursor.execute(
        "SELECT pg_try_advisory_xact_lock(%s)",
        (WAREHOUSE_LOCK_ID,),
    )

    if cursor.fetchone()[0] is not True:
        raise RuntimeError("Another warehouse publication is running")


def find_publication(cursor, fingerprint):
    cursor.execute(
        """
        SELECT execution_id, row_counts, published_at
        FROM dw.etl_publicaciones
        WHERE source_fingerprint = %s
        """,
        (fingerprint,),
    )

    return cursor.fetchone()


def latest_publication(cursor):
    cursor.execute(
        """
        SELECT execution_id, source_fingerprint
        FROM dw.etl_publicaciones
        ORDER BY published_at DESC, execution_id DESC
        LIMIT 2
        """
    )

    rows = cursor.fetchall()

    if not rows:
        return None

    return rows[0]


def record_publication(
    cursor,
    execution_id,
    fingerprint,
    counts,
):
    cursor.execute(
        """
        INSERT INTO dw.etl_publicaciones (
            execution_id,
            source_fingerprint,
            row_counts
        )
        VALUES (%s, %s, %s)
        """,
        (
            execution_id,
            fingerprint,
            Jsonb(counts),
        ),
    )


def publish_warehouse(
    connection,
    gold,
    fingerprint,
    *,
    allow_full_replace=False,
):
    if allow_full_replace is not True:
        raise ValueError("Full warehouse replacement is not authorized")

    if gold.get("publication_ready") is not True:
        raise ValueError("Gold publication is not approved")

    if not isinstance(fingerprint, str) or not re.fullmatch(
        r"[0-9a-f]{64}", fingerprint
    ):
        raise ValueError("Invalid source fingerprint")

    if connection.info.transaction_status != TransactionStatus.IDLE:
        raise ValueError("Expected an idle database connection")

    execution_id = uuid4()

    with connection.transaction():
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")

            cursor.execute("SET LOCAL TIME ZONE 'UTC'")

            cursor.execute("SET LOCAL lock_timeout = '10s'")

            acquire_publication_lock(cursor)

            cursor.execute("SELECT to_regclass('dw.etl_gold_current')")
            if cursor.fetchone()[0] is not None:
                raise ValueError("Warehouse requires the differential Gold publisher")

            existing = find_publication(cursor, fingerprint)

            if existing is not None:
                latest = latest_publication(cursor)

                if latest is None or latest[0] != existing[0]:
                    raise ValueError("Historical publication is no longer current")

                return {
                    "status": "ALREADY_PUBLISHED",
                    "execution_id": str(existing[0]),
                    "source_fingerprint": fingerprint,
                    "row_counts": existing[1],
                }

            staged_counts = stage_gold(cursor, gold)

            warehouse_counts = replace_warehouse(cursor, staged_counts)

            clear_staging(cursor)

            record_publication(
                cursor,
                execution_id,
                fingerprint,
                warehouse_counts,
            )

    return {
        "status": "PUBLISHED",
        "execution_id": str(execution_id),
        "source_fingerprint": fingerprint,
        "row_counts": warehouse_counts,
    }
