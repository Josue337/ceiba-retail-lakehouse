"""Exercise publication evidence and the two-store failure boundary offline."""

import hashlib
from contextlib import nullcontext
from dataclasses import replace
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from botocore.exceptions import ClientError
from psycopg.pq import TransactionStatus

from pipelines.common.control_store import ControlStore
from pipelines.common.glue_runtime import RuntimeConfig
from pipelines.common.publication_control import LEASE_SECONDS, PublicationControl
from pipelines.common.publication_identity import build_identity
from pipelines.common.versioned_output import put_manifest
from pipelines.gold import execution as gold
from pipelines.silver.execution import INVENTORY, canonical_json, verify_local_inventory
from tests.unit.test_publication_control import MemoryDynamoDB

CONFIG = RuntimeConfig(
    "silver",
    "synthetic",
    "ceiba-test-local",
    "1" * 12,
    "a" * 32,
    "control",
    "manifests/silver-input/synthetic.json",
    "synthetic-v1",
    "b" * 64,
    "c" * 40,
)

GOLD_OPTIONS = {
    "hmac_secret_id": "synthetic",
    "hmac_secret_version_id": "synthetic-v1",
    "timestamp_basis": "utc",
    "warehouse_model_version": "optimized-v1",
}


def gold_control(store, clock, owner, *, generation=0, predecessor=None):
    config = replace(
        CONFIG,
        stage="gold",
        execution_id=owner,
        manifest_key=f"silver/runs/execution_id={'a' * 32}/_published.json",
    )
    identity = build_identity(
        config,
        expected_generation=generation,
        expected_predecessor=predecessor,
        gold_options=GOLD_OPTIONS,
    )
    return PublicationControl(
        store,
        identity,
        owner=owner,
        clock=lambda: clock[0],
        bootstrap_authorized=generation == 0,
    )


def test_gold_recovers_after_commit_without_loading_again(monkeypatch, tmp_path):
    database = MemoryDynamoDB()
    store = ControlStore(database, "gold-control", stage="gold")
    clock = [1000]
    first = gold_control(store, clock, "a" * 32)
    cursor = Mock()
    cursor.fetchone.return_value = (False,)
    connection = SimpleNamespace(
        info=SimpleNamespace(transaction_status=TransactionStatus.IDLE),
        transaction=lambda: nullcontext(),
        cursor=lambda: nullcontext(cursor),
    )
    pointer = [None]

    def update(_cursor, generation, silver, control, reference, body):
        pointer[0] = (
            generation,
            silver["generation"],
            silver["fingerprint"],
            control.fingerprint,
            control.owner,
            reference,
            body,
        )

    load = Mock(return_value=({"fact_factura": 1}, {"fact_factura": {"inserted": 1}}))
    monkeypatch.setattr(gold, "load_snapshot", load)
    monkeypatch.setattr(gold, "read_pointer", lambda _: pointer[0])
    monkeypatch.setattr(gold, "update_pointer", update)
    monkeypatch.setattr(gold, "acquire_publication_lock", Mock())
    record = Mock()
    monkeypatch.setattr(gold, "record_publication", record)
    read = Mock(return_value=({"generation": 1, "fingerprint": "d" * 64}, {}))
    with pytest.raises(TimeoutError, match="receipt unavailable"):
        gold.publish_gold(
            connection,
            first,
            read,
            Mock(),
            Mock(),
            Mock(side_effect=TimeoutError("receipt unavailable")),
        )
    assert store.read("CURRENT")["CURRENT"] is None

    # The new attempt claims a greater fencing token and completes the original receipt.
    clock[0] += LEASE_SECONDS + 1
    retry = gold_control(store, clock, "b" * 32)
    result = gold.publish_gold(
        connection,
        retry,
        read,
        Mock(),
        Mock(),
        lambda reference, body: gold.local_receipt(tmp_path, reference, body),
    )
    assert result["status"] == "RECOVERED"
    assert result["execution_id"] == first.owner
    output_key = result["current"]["output_manifest"]["manifest_key"]
    assert output_key.endswith(f"{first.owner}/_published.json")
    assert (tmp_path / first.owner / "_published.json").is_file()
    read.assert_called_once()
    record.assert_called_once()
    load.assert_called_once()
    assert (
        gold.publish_gold(
            connection,
            retry,
            Mock(),
            Mock(),
            Mock(),
            Mock(),
        )["status"]
        == "ALREADY_PUBLISHED"
    )


def test_silver_manifest_rejects_tampered_parquet_inventory(tmp_path):
    control = PublicationControl(
        ControlStore(MemoryDynamoDB(), "control"),
        build_identity(CONFIG, expected_generation=0, expected_predecessor=None),
        owner=CONFIG.execution_id,
    )
    tables = []
    for group, inventory in INVENTORY.items():
        for table in sorted(inventory):
            path = tmp_path / group / table / "part-000.parquet"
            path.parent.mkdir(parents=True)
            path.write_bytes(b"synthetic")
            tables.append(
                {
                    "group": group,
                    "table": table,
                    "path": f"{group}/{table}",
                    "rows": 0,
                    "schema": {"type": "struct", "fields": []},
                    "objects": [
                        {
                            "path": path.relative_to(tmp_path).as_posix(),
                            "size_bytes": len(b"synthetic"),
                            "sha256": hashlib.sha256(b"synthetic").hexdigest(),
                        }
                    ],
                }
            )
    body = canonical_json(
        {
            "schema_version": "1.0.0",
            "stage": "silver-local",
            "execution_id": control.owner,
            "identity": control.identity,
            "fingerprint": control.fingerprint,
            "generation": 1,
            "quarantine": {"family_count": 0},
            "tables": tables,
            "total_rows": 0,
        }
    )
    (tmp_path / "_published.json").write_bytes(body)
    digest = hashlib.sha256(body).hexdigest()
    ref = {
        "manifest_key": f"silver/runs/execution_id={control.owner}/_published.json",
        "manifest_version_id": digest,
        "manifest_sha256": digest,
    }
    assert verify_local_inventory(tmp_path, ref)["generation"] == 1
    path.write_bytes(b"synth3tic")
    with pytest.raises(ValueError, match="object checksum"):
        verify_local_inventory(tmp_path, ref)


@pytest.mark.parametrize(
    "previous", [None, b'{"stage":"silver"}', b'{"stage":"other"}']
)
def test_versioned_output_retries_only_identical_payload(previous):
    s3 = Mock()
    key = f"silver/runs/execution_id={CONFIG.execution_id}/_published.json"
    payload = canonical_json({"stage": "silver"})
    version = "test-version"
    s3.put_object.return_value = {"VersionId": version}
    if previous is not None:
        s3.put_object.side_effect = ClientError(
            {"Error": {"Code": "PreconditionFailed"}},
            "PutObject",
        )
    stored = payload if previous is None else previous
    s3.head_object.return_value = {
        "VersionId": version,
        "ServerSideEncryption": "AES256",
    }
    s3.get_object.return_value = {
        "VersionId": version,
        "ContentLength": len(stored),
        "Body": BytesIO(stored),
    }
    if stored != payload:
        with pytest.raises(ValueError, match="SHA-256 mismatch"):
            put_manifest(s3, CONFIG, key, payload)
    else:
        assert put_manifest(s3, CONFIG, key, payload) == {
            "manifest_key": key,
            "manifest_version_id": version,
            "manifest_sha256": hashlib.sha256(payload).hexdigest(),
        }
    assert s3.put_object.call_args.kwargs["IfNoneMatch"] == "*"
    assert s3.get_object.call_args.kwargs["VersionId"] == version


@pytest.mark.parametrize(
    ("response_version", "head_version", "encryption", "error"),
    [
        (None, "v1", "AES256", "Invalid S3 version ID"),
        ("null", "v1", "AES256", "Invalid S3 version ID"),
        ("v1", None, "AES256", "Invalid S3 version ID"),
        ("v1", "v2", "AES256", "version changed"),
        ("v1", "v1", "aws:kms", "Unexpected publication manifest encryption"),
    ],
)
def test_versioned_output_rejects_invalid_publication_reference(
    response_version, head_version, encryption, error
):
    s3 = Mock()
    payload = canonical_json({"stage": "gold"})
    s3.put_object.return_value = {"VersionId": response_version}
    s3.head_object.return_value = {
        "VersionId": head_version,
        "ServerSideEncryption": encryption,
    }
    s3.get_object.return_value = {
        "VersionId": head_version,
        "ContentLength": len(payload),
        "Body": BytesIO(payload),
    }
    with pytest.raises(ValueError, match=error):
        put_manifest(s3, CONFIG, "gold/_published.json", payload)
    assert s3.put_object.call_count == 1
