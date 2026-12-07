"""Check immutable Gold Parquet, catalog handoff and synthetic DW equivalence."""

import hashlib
import json
from base64 import b64encode
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock

import psycopg
import pytest
from botocore.exceptions import ClientError
from botocore.response import StreamingBody

from pipelines.common.control_store import ControlStore
from pipelines.common.publication_identity import (
    build_identity,
    publication_fingerprint,
)
from pipelines.common.versioned_output import put_manifest
from pipelines.gold.backfill import backfill_generation_one
from pipelines.gold.materialization import (
    PHYSICAL_VERSION,
    materialize,
    verify_physical,
)
from pipelines.silver.execution import INVENTORY, canonical_json
from scripts.catalog_silver_gold_athena import build_plan, publish_catalog, verify_seals
from tests.integration.test_gold_rollback import audit_state, snapshot
from tests.integration.test_phase2_local import (
    spark_session,  # noqa: F401
    warehouse,  # noqa: F401
    warehouse_state,
)
from tests.unit.test_phase2_publication import CONFIG, gold_control
from tests.unit.test_publication_control import MemoryDynamoDB


class FilesystemS3:
    def __init__(self, root, config):
        self.root = root
        self.config = config
        self.metadata = {}
        self.versions = {}
        self.policy = None

    def check(self, Bucket, ExpectedBucketOwner):
        assert (
            Bucket == self.config.bucket
            and ExpectedBucketOwner == self.config.bucket_owner
        )

    def get_bucket_versioning(self, **kwargs):
        self.check(**kwargs)
        return {"Status": "Enabled"}

    def get_bucket_policy(self, **kwargs):
        self.check(**kwargs)
        return {"Policy": json.dumps(self.policy)}

    def list_objects_v2(self, Prefix, MaxKeys=None, **kwargs):
        self.check(**kwargs)
        entries = []
        for path in sorted(self.root.rglob("*")):
            key = path.relative_to(self.root).as_posix()
            if (
                path.is_file()
                and key.startswith(Prefix)
                and not path.name.startswith(".")
            ):
                head = self.head_object(Key=key, **kwargs)
                entries.append(
                    {"Key": key, "ETag": head["ETag"], "Size": head["ContentLength"]}
                )
        return {"Contents": entries[:MaxKeys]}

    def get_paginator(self, name):
        assert name == "list_objects_v2"
        return SimpleNamespace(
            paginate=lambda **kwargs: [self.list_objects_v2(**kwargs)]
        )

    def head_object(self, Key, VersionId=None, **kwargs):
        self.check(**kwargs)
        raw = (self.root / Key).read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        version = self.versions.setdefault(Key, digest)
        assert VersionId is None or version == VersionId
        return {
            "VersionId": version,
            "ETag": f'"{digest[:32]}"',
            "ContentLength": len(raw),
            "ServerSideEncryption": "AES256",
            "Metadata": self.metadata.get(Key, {}),
        }

    def get_object(self, Key, VersionId, IfMatch=None, **kwargs):
        head = self.head_object(Key=Key, VersionId=VersionId, **kwargs)
        assert IfMatch is None or head["ETag"] == IfMatch
        raw = BytesIO((self.root / Key).read_bytes())
        return {**head, "Body": StreamingBody(raw, head["ContentLength"])}

    def put_object(
        self,
        Key,
        Body,
        IfNoneMatch,
        ChecksumSHA256,
        ServerSideEncryption,
        ContentLength=None,
        ContentType=None,
        Metadata=None,
        **kwargs,
    ):
        self.check(**kwargs)
        assert IfNoneMatch == "*" and ServerSideEncryption == "AES256"
        raw = Body if isinstance(Body, bytes) else Body.read()
        assert ContentLength is None or ContentLength == len(raw)
        assert ChecksumSHA256 == b64encode(hashlib.sha256(raw).digest()).decode()
        path = self.root / Key
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with path.open("xb") as stream:
                stream.write(raw)
        except FileExistsError:
            raise ClientError(
                {"Error": {"Code": "PreconditionFailed"}}, "PutObject"
            ) from None
        self.metadata[Key] = Metadata or {}
        return self.head_object(Key=Key, **kwargs)

    def reference(self, key, body):
        return put_manifest(self, self.config, key, canonical_json(body))

    def stored_part(self, key):
        path = self.root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"synthetic catalog metadata test")
        head = self.head_object(
            Key=key,
            Bucket=self.config.bucket,
            ExpectedBucketOwner=self.config.bucket_owner,
        )
        return {
            "key": key,
            "version_id": head["VersionId"],
            "etag": head["ETag"],
            "size_bytes": head["ContentLength"],
        }


def spark_snapshot(spark, original):
    def data_type(column, value):
        if isinstance(value, Decimal):
            return "decimal(18,3)" if column == "cantidad" else "decimal(18,2)"
        if column in {"latitud", "longitud"}:
            return "decimal(9,6)"
        if column == "area_venta_m2":
            return "decimal(8,2)"
        if column == "cuotas":
            return "smallint"
        if isinstance(value, datetime):
            return "timestamp"
        if isinstance(value, date) or column in {"fecha_cierre", "vigente_hasta"}:
            return "date"
        if type(value) is bool:
            return "boolean"
        if type(value) is int:
            return "bigint"
        return "string"

    return {
        group: {
            table: spark.createDataFrame(
                frame.rows,
                ", ".join(
                    f"{column} {data_type(column, value)}"
                    for column, value in zip(frame.columns, frame.rows[0], strict=True)
                ),
            ).coalesce(1)
            for table, frame in tables.items()
        }
        for group, tables in original.items()
    }


def test_parquet_roundtrip(spark_session, tmp_path):  # noqa: F811
    config = replace(CONFIG, stage="gold")
    s3 = FilesystemS3(tmp_path, config)
    snap = spark_snapshot(
        spark_session, snapshot(Decimal("50000.02"), datetime(2026, 8, 1, 10))
    )
    binding = {
        "generation": 2,
        "fingerprint": "b" * 64,
        "silver_reference": {
            "manifest_key": config.manifest_key,
            "manifest_version_id": config.manifest_version_id,
            "manifest_sha256": config.manifest_sha256,
        },
    }
    write = lambda: materialize(  # noqa: E731
        spark_session,
        s3,
        config,
        snap,
        binding,
        lambda: None,
        uri=lambda key: str(tmp_path / key),
    )
    reread, reports = write()
    assert len(reports) == 12 and all(report["rows"] == 1 for report in reports)
    assert reread["facts"]["fact_factura"].first().total == Decimal("50000.02")
    assert all(
        "snappy" in path.name for path in (tmp_path / "artifacts").rglob("*.parquet")
    )
    body = {
        **binding,
        "schema_version": PHYSICAL_VERSION,
        "execution_id": config.execution_id,
        "equivalence": "business_keys",
        "identity": {
            "input_manifest": {
                key.removeprefix("manifest_"): value
                for key, value in binding["silver_reference"].items()
            }
        },
        "row_counts": {report["table"]: 1 for report in reports},
        "tables": reports,
    }
    verify_physical(s3, config, body)
    with pytest.raises(ValueError, match="already exists"):
        write()
    key = reports[0]["objects"][0]["key"]
    s3.versions[key] = "replacement"
    # Keep the approved version available while exposing different current data.
    with pytest.raises((AssertionError, ValueError)):
        verify_physical(s3, config, body)


def committed(store, body, ref):
    current = {
        "generation": body["generation"],
        "fingerprint": body["fingerprint"],
        "output_manifest": ref,
    }
    run = {
        **current,
        "status": "PUBLISHED",
        "owner_token": body["execution_id"],
        "identity": body["identity"],
    }
    store.commit(
        [
            store.replace("CURRENT", None, current),
            store.replace(f"RUN#{body['fingerprint']}", None, run),
        ],
        request_token="catalog-test",
    )


def silver_publication(s3, store):
    identity = build_identity(CONFIG, expected_generation=0, expected_predecessor=None)
    prefix = f"silver/runs/execution_id={CONFIG.execution_id}/"
    tables = []
    for group, names in INVENTORY.items():
        for name in sorted(names):
            tables.append(
                {
                    "group": group,
                    "table": name,
                    "rows": 1,
                    "schema": {"fields": [{"name": "id", "type": "integer"}]},
                    "objects": [
                        s3.stored_part(f"{prefix}{group}/{name}/part-00000.parquet")
                    ],
                }
            )
    body = {
        "stage": "silver",
        "schema_version": "1.0.0",
        "fingerprint": publication_fingerprint(identity),
        "execution_id": CONFIG.execution_id,
        "identity": identity,
        "generation": 1,
        "tables": tables,
        "total_rows": len(tables),
    }
    ref = s3.reference(prefix + "_published.json", body)
    committed(store, body, ref)
    return ref, body


def test_catalog_requires_exact_publications_and_retries(tmp_path):
    config = replace(CONFIG, stage="gold", execution_id="b" * 32)
    s3 = FilesystemS3(tmp_path, config)
    silver = ControlStore(MemoryDynamoDB(), "silver")
    gold = ControlStore(MemoryDynamoDB(), "gold", stage="gold")
    silver_ref, silver_body = silver_publication(s3, silver)
    control = gold_control(gold, [1000], config.execution_id)
    identity = {
        **control.identity,
        "input_manifest": {
            key.removeprefix("manifest_"): value for key, value in silver_ref.items()
        },
    }
    binding = {
        "generation": 1,
        "fingerprint": publication_fingerprint(identity),
        "silver_reference": silver_ref,
    }
    body = {
        **binding,
        "stage": "gold",
        "schema_version": PHYSICAL_VERSION,
        "identity": identity,
        "execution_id": config.execution_id,
        "silver_generation": 1,
        "silver_fingerprint": silver_body["fingerprint"],
        "equivalence": "business_keys",
    }
    from pipelines.gold.differential import TOTAL_COLUMNS
    from pipelines.gold.loader import TABLE_COLUMNS

    prefix = f"gold/runs/execution_id={config.execution_id}/"
    body["tables"] = [
        {
            **binding,
            "table": table,
            "rows": 1,
            "schema": {
                "fields": [
                    {
                        "name": column,
                        "type": "decimal(14,2)"
                        if column in TOTAL_COLUMNS.get(table, ())
                        else "string",
                    }
                    for column in columns
                ]
            },
            "objects": [s3.stored_part(f"{prefix}data/{table}/part-00000000.parquet")],
        }
        for table, columns in TABLE_COLUMNS.items()
    ]
    body["row_counts"] = dict.fromkeys(TABLE_COLUMNS, 1)
    ref = s3.reference(prefix + "_published.json", body)
    committed(gold, body, ref)
    plan = build_plan(s3, config, silver, gold, silver_ref, ref, None)
    assert len(plan["tables"]) == 29
    assert sum(name.startswith("silver_") for name in plan["tables"]) == 17
    for table in plan["tables"].values():
        location = table["StorageDescriptor"]["Location"]
        assert "/runs/execution_id=" in location and not location.endswith("/runs/")
    s3.policy = {"Statement": []}
    with pytest.raises(ValueError, match="sealed"):
        verify_seals(s3, config, plan)
    s3.policy["Statement"].append(
        {
            "Sid": "SealAthenaPublicationPaths",
            "Effect": "Deny",
            "Principal": "*",
            "Action": ["s3:PutObject", "s3:DeleteObject", "s3:DeleteObjectVersion"],
            "Resource": [
                f"arn:aws:s3:::{config.bucket}/{path}*" for path in plan["sealed_paths"]
            ],
        }
    )
    verify_seals(s3, config, plan)

    glue = Mock()
    glue.exceptions.AlreadyExistsException = FileExistsError
    database = {}
    tables = {}

    def create_db(**kwargs):
        if database:
            raise FileExistsError
        database.update(kwargs["DatabaseInput"])

    def create_table(**kwargs):
        table = kwargs["TableInput"]
        if table["Name"] in tables:
            raise FileExistsError
        if len(tables) == 4 and not failed[0]:
            failed[0] = True
            raise TimeoutError
        tables[table["Name"]] = table

    failed = [False]
    glue.create_database.side_effect = create_db
    glue.get_database.side_effect = lambda **_: {"Database": database}
    glue.create_table.side_effect = create_table
    glue.get_paginator.return_value.paginate.side_effect = lambda **_: [
        {"TableList": list(tables.values())}
    ]
    glue.update_database.side_effect = lambda **kw: database.update(kw["DatabaseInput"])
    with pytest.raises(TimeoutError):
        publish_catalog(glue, config.bucket_owner, plan, lambda: None)
    assert database["Parameters"]["ceiba_status"] == "staging"
    glue.update_database.assert_not_called()
    publish_catalog(glue, config.bucket_owner, plan, lambda: None)
    publish_catalog(glue, config.bucket_owner, plan, lambda: None)
    assert database["Parameters"]["ceiba_status"] == "ready"
    glue.update_database.assert_called_once()

    with pytest.raises(ValueError, match="no longer current"):
        build_plan(
            s3,
            config,
            silver,
            gold,
            silver_ref,
            {**ref, "manifest_version_id": "older"},
            None,
        )
    s3.stored_part(
        body["tables"][0]["objects"][0]["key"].replace("00000000", "00000001")
    )
    with pytest.raises(ValueError, match="inventory mismatch"):
        build_plan(s3, config, silver, gold, silver_ref, ref, None)


def test_legacy_backfill_preserves_dw_and_recovers(
    warehouse,  # noqa: F811
    spark_session,  # noqa: F811
    tmp_path,
    monkeypatch,
):
    from pipelines.common.publication_control import PublicationControl
    from pipelines.gold.differential import verify_snapshot
    from pipelines.gold.execution import publish_gold

    config = replace(CONFIG, stage="gold", execution_id="b" * 32)
    s3 = FilesystemS3(tmp_path, config)
    silver_store = ControlStore(MemoryDynamoDB(), "silver")
    store = ControlStore(MemoryDynamoDB(), config.control_table, stage="gold")
    silver_ref, silver = silver_publication(s3, silver_store)
    config = replace(config, **silver_ref)
    identity = build_identity(
        config,
        expected_generation=0,
        expected_predecessor=None,
        gold_options=gold_control(store, [1000], config.execution_id).identity["gold"],
    )
    first = PublicationControl(
        store, identity, owner="c" * 32, bootstrap_authorized=True
    )
    amount = Decimal("50000.02")
    stamp = datetime(2026, 8, 1, 10)
    data = snapshot(amount, stamp)
    with psycopg.connect(warehouse, options="-c role=ceiba_etl") as conn:
        publication = publish_gold(
            conn,
            first,
            lambda: (silver, None),
            lambda _: data,
            lambda: None,
            lambda ref, body: s3.reference(ref["manifest_key"], body),
        )
    assert publication["schema_version"] == "1.0.0"
    original_ref = publication["current"]["output_manifest"]
    before = warehouse_state(warehouse), audit_state(warehouse), store.read("CURRENT")

    with psycopg.connect(warehouse, options="-c role=ceiba_etl") as conn:
        with pytest.raises(ValueError, match="content mismatch"), conn.transaction():
            verify_snapshot(conn.cursor(), snapshot(amount + Decimal("0.01"), stamp))

    retry = PublicationControl(store, identity, owner=config.execution_id)
    frame = spark_snapshot(spark_session, data)

    def write(gold, binding, renew):
        return materialize(
            spark_session,
            s3,
            config,
            gold,
            binding,
            renew,
            uri=lambda key: str(tmp_path / key),
        )

    check_silver = Mock(return_value=silver)
    original_put = s3.put_object

    def lose_response(**kwargs):
        result = original_put(**kwargs)
        if kwargs["Key"].endswith("_physical_v1.json"):
            raise TimeoutError("lost supplemental PUT acknowledgment")
        return result

    def backfill(write_snapshot):
        with psycopg.connect(warehouse, options="-c role=ceiba_etl") as conn:
            return backfill_generation_one(
                conn,
                s3,
                config,
                retry,
                original_ref,
                lambda: (silver, None),
                lambda _: frame,
                lambda: None,
                write_snapshot,
                check_silver,
            )

    monkeypatch.setattr(s3, "put_object", lose_response)
    with pytest.raises(TimeoutError, match="acknowledgment"):
        backfill(write)
    monkeypatch.setattr(s3, "put_object", original_put)
    result = backfill(Mock(side_effect=AssertionError("must reuse the supplement")))
    assert result["status"] == "ALREADY_PUBLISHED"
    plan = build_plan(
        s3,
        config,
        silver_store,
        store,
        silver_ref,
        original_ref,
        result["supplemental_manifest"],
    )
    assert len(plan["tables"]) == 29
    assert (
        "/execution_id=" + config.execution_id
        in plan["tables"]["fact_factura"]["StorageDescriptor"]["Location"]
    )
    assert before == (
        warehouse_state(warehouse),
        audit_state(warehouse),
        store.read("CURRENT"),
    )
    check_silver.return_value = {**silver, "generation": 2}
    with pytest.raises(ValueError, match="differs from the Gold receipt"):
        backfill(Mock(side_effect=AssertionError))


def test_physical_receipt_recovers_uncertain_commit_and_ddb_handoff(
    warehouse,  # noqa: F811
    tmp_path,
    monkeypatch,
):
    from contextlib import contextmanager

    from pipelines.common.publication_control import LEASE_SECONDS
    from pipelines.gold.execution import publish_gold
    from pipelines.gold.publication_manifest import check_receipt, read_version

    config = replace(CONFIG, stage="gold")
    s3 = FilesystemS3(tmp_path, config)
    store = ControlStore(MemoryDynamoDB(), config.control_table, stage="gold")
    clock = [1000]
    amount = Decimal("50000.02")
    data = snapshot(amount, datetime(2026, 8, 1, 10))
    source = {"generation": 1, "fingerprint": "d" * 64}
    transform = Mock(return_value=data)
    first = gold_control(store, clock, config.execution_id)
    write = Mock(
        side_effect=lambda gold, binding, renew: (
            gold,
            [{"table": "fact_factura", **binding}],
        )
    )

    def save(receipt, body):
        return s3.reference(receipt["manifest_key"], body)

    verify = Mock(
        side_effect=lambda ref, body, stored=None: (
            check_receipt(ref, body)
            if stored is None
            else read_version(s3, config, stored)
        )
    )

    def run(conn, control, silver=source):
        return publish_gold(
            conn,
            control,
            lambda: (silver, None),
            transform,
            lambda: None,
            save,
            materialize=write,
            verify_output=verify,
        )

    with psycopg.connect(warehouse, options="-c role=ceiba_etl") as conn:

        @contextmanager
        def uncertain():
            with conn.transaction():
                yield
            raise TimeoutError("commit acknowledgment lost")

        with pytest.raises(TimeoutError, match="commit acknowledgment"):
            run(
                SimpleNamespace(
                    info=conn.info, cursor=conn.cursor, transaction=uncertain
                ),
                first,
            )
    assert store.read("CURRENT")["CURRENT"] is None
    pointer, count = audit_state(warehouse)
    assert count == 1 and pointer[6]["schema_version"] == PHYSICAL_VERSION
    before = warehouse_state(warehouse)
    assert before[3:] == (amount,) * 3

    clock[0] += LEASE_SECONDS + 1
    retry = gold_control(store, clock, "b" * 32)
    with monkeypatch.context() as patch:
        patch.setattr(
            retry, "complete", Mock(side_effect=TimeoutError("DynamoDB unavailable"))
        )
        with psycopg.connect(warehouse, options="-c role=ceiba_etl") as conn:
            with pytest.raises(TimeoutError, match="DynamoDB"):
                run(conn, retry)
    assert store.read("CURRENT")["CURRENT"] is None
    assert (tmp_path / pointer[5]["manifest_key"]).exists()

    clock[0] += LEASE_SECONDS + 1
    recovery = gold_control(store, clock, "c" * 32)
    with psycopg.connect(warehouse, options="-c role=ceiba_etl") as conn:
        assert run(conn, recovery)["status"] == "RECOVERED"
        stale = gold_control(
            store,
            clock,
            "d" * 32,
            generation=1,
            predecessor=first.fingerprint,
        )
        with pytest.raises(ValueError, match="Stale Silver"):
            run(conn, stale)
    assert warehouse_state(warehouse) == before
    assert audit_state(warehouse) == (pointer, count)
    assert transform.call_count == write.call_count == 1
