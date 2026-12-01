import json
import re
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import Mock

import boto3
import pytest
from botocore.exceptions import ClientError, ReadTimeoutError
from botocore.stub import ANY, Stubber

from pipelines.ingestion import incremental_publication as cloud
from pipelines.ingestion import incremental_source as local
from pipelines.ingestion.ingest_incremental import configured_destination, main
from pipelines.ingestion.upload_landing import (
    checksum_base64,
    load_manifest,
    upload_file,
)

BUCKET = "ceiba-test"
OWNER = "000000000000"
DESTINATION = cloud.Destination(BUCKET, OWNER)
MARKER = "artifacts/manifests/incremental/lote=01/_published.json"
STAMP = int(datetime(2026, 12, 2, 2, tzinfo=UTC).timestamp())


def service_error(code, status=400):
    return ClientError(
        {
            "Error": {"Code": code, "Message": "private@example.invalid"},
            "ResponseMetadata": {"HTTPStatusCode": status},
        },
        "SyntheticOperation",
    )


def refs():
    return {
        "cliente": {
            "fields": [{"name": "customer_id"}],
            "business_key": ["customer_id"],
        },
        "factura": {"fields": [{"name": "invoice_id"}], "business_key": ["invoice_id"]},
        "detalle_factura": {
            "fields": [{"name": "invoice_id"}, {"name": "line_number"}],
            "business_key": ["invoice_id", "line_number"],
        },
        "pago_factura": {
            "fields": [{"name": "invoice_id"}, {"name": "amount"}],
            "business_key": ["invoice_id"],
        },
    }


@pytest.fixture
def sources(tmp_path, monkeypatch):
    root = tmp_path / "input"
    contract = {"version": "1.0.0", "encoding": "UTF-8", "batches": {}}
    data = {
        "lote_01": {
            "clientes.csv": (b"customer_id\n01\n", "cliente"),
            "facturas.csv": (b"invoice_id\nAB\n", "factura"),
        },
        "lote_02": {
            "clientes.jsonl": (b'{"customerId":"01"}\n', "cliente"),
            "ventas.jsonl": (
                b'{"invoiceId":"AB","detalle":[{"lineNumber":1}],"pagos":[{"amount":1.20}]}\n',
                "factura",
            ),
        },
    }
    for batch, files in data.items():
        directory = root / "lotes" / batch
        directory.mkdir(parents=True)
        specs = {}
        for name, (content, table) in files.items():
            (directory / name).write_bytes(content)
            specs[name] = {
                "table": table,
                "size_bytes": len(content),
                "sha256": local.digest(content),
                "records": 1,
                "format": name.split(".")[-1],
            }
            if name == "ventas.jsonl":
                specs[name]["children"] = {
                    "detalle": {"table": "detalle_factura", "records": 1},
                    "pagos": {"table": "pago_factura", "records": 1},
                }
        contract["batches"][batch] = {"source_period": "2026-07", "files": specs}
    schema_file = tmp_path / "schema.json"
    contract_file = tmp_path / "contract.json"
    schema_file.write_text(json.dumps(refs()), encoding="utf-8")
    contract_file.write_text(json.dumps(contract), encoding="utf-8")
    monkeypatch.setattr(local, "CONTRACT", contract_file)
    monkeypatch.setattr(local, "BRONZE_SCHEMA", schema_file)
    return root, contract


@pytest.fixture
def batch(sources):
    return local.inspect_batch(sources[0], "lote_01")


@pytest.mark.parametrize(
    ("batch_id", "name", "content", "code"),
    [
        ("lote_01", "clientes.csv", b"wrong\n01\n", "CSV_HEADER_MISMATCH"),
        ("lote_01", "clientes.csv", b"customer_id\n01,02\n", "INVALID_CSV_RECORD"),
        ("lote_01", "clientes.csv", b"customer_id\n\xff1\n", "INVALID_UTF8"),
        ("lote_01", "clientes.csv", b"customer_id\n", "RECORD_COUNT_MISMATCH"),
        (
            "lote_02",
            "clientes.jsonl",
            b"private@example.invalid",
            "INVALID_JSONL_RECORD",
        ),
        (
            "lote_02",
            "clientes.jsonl",
            b'{"customerId":"1","customerId":"2"}\n',
            "INVALID_JSONL_RECORD",
        ),
        ("lote_02", "clientes.jsonl", b'{"customerId":[] }\n', "JSONL_FIELDS_MISMATCH"),
        (
            "lote_02",
            "ventas.jsonl",
            b'{"invoiceId":"AB","detalle":[],"pagos":{}}\n',
            "INVALID_JSONL_ARRAY",
        ),
        (
            "lote_02",
            "ventas.jsonl",
            b'{"invoiceId":"AB","detalle":[],"pagos":[]}\n',
            "RECORD_COUNT_MISMATCH",
        ),
    ],
)
def test_invalid_data(sources, batch_id, name, content, code):
    root, contract = sources
    (root / "lotes" / batch_id / name).write_bytes(content)
    contract["batches"][batch_id]["files"][name].update(
        size_bytes=len(content), sha256=local.digest(content)
    )
    local.CONTRACT.write_text(json.dumps(contract), encoding="utf-8")
    with pytest.raises(local.IngestionError, match=code) as error:
        local.inspect_batch(root, batch_id)
    assert "private@" not in str(error.value)


@pytest.mark.parametrize("target", ["file", "directory", "unexpected", "wrong_size"])
def test_invalid_file_set_or_path(sources, tmp_path, target):
    root, _ = sources
    directory = root / "lotes" / "lote_01"
    path = directory / "clientes.csv"
    outside = tmp_path / "outside"
    if target == "file":
        path.rename(outside)
        path.symlink_to(outside)
    elif target == "directory":
        directory.rename(outside)
        directory.symlink_to(outside, target_is_directory=True)
    elif target == "unexpected":
        (directory / "unexpected.csv").touch()
    else:
        path.write_bytes(b"extra bytes")
    with pytest.raises(local.IngestionError):
        local.inspect_batch(root, "lote_01")


def test_reserved_batch_and_path_are_rejected_before_open(sources):
    root, _ = sources
    with pytest.raises(local.IngestionError, match="UNSUPPORTED_BATCH"):
        local.inspect_batch(root, "lote_03")
    with pytest.raises(local.IngestionError, match="UNAUTHORIZED_PATH"):
        local.inspect_batch(root / ".." / "input", "lote_01")
    with pytest.raises(local.IngestionError, match="UNAUTHORIZED_PATH"):
        local.inspect_batch(root / "lote_03" / "trap", "lote_01")


@pytest.mark.parametrize("batch_id", ["lote_01", "lote_02"])
def test_inspection_uses_no_aws(sources, monkeypatch, capsys, batch_id):
    root, _ = sources
    session = Mock(side_effect=AssertionError("AWS must not be used"))
    monkeypatch.setattr(boto3, "Session", session)
    assert main(["--batch", batch_id, "--data-dir", str(root)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "VALIDATED"
    assert report["totals"]["records"] == 2
    assert report["totals"].keys() == {"files", "bytes", "records"}
    if batch_id == "lote_02":
        sales = report["files"][1]
        assert sales["name"] == "ventas.jsonl"
        assert sales["detail_records"] == sales["payment_records"] == 1
    assert all(len(f["sha256"]) == 64 for f in report["files"])
    session.assert_not_called()


def test_configured_destination_rejects_invalid_or_other_bucket(monkeypatch):
    monkeypatch.setenv("CEIBA_LAKEHOUSE_BUCKET", BUCKET)
    monkeypatch.setenv("CEIBA_LAKEHOUSE_OWNER", "invalid")
    with pytest.raises(local.IngestionError, match="INVALID_DESTINATION_CONFIGURATION"):
        configured_destination(BUCKET)
    monkeypatch.setenv("CEIBA_LAKEHOUSE_OWNER", OWNER)
    with pytest.raises(local.IngestionError, match="UNAUTHORIZED_DESTINATION"):
        configured_destination("ceiba-other-test")
    assert configured_destination(BUCKET) == DESTINATION


def test_execute_validates_all_files_before_creating_clients(
    sources, monkeypatch, capsys
):
    root, _ = sources
    (root / "lotes/lote_01/facturas.csv").write_bytes(b"private@example.invalid")
    session = Mock()
    monkeypatch.setattr(boto3, "Session", session)
    assert (
        main(
            [
                "--batch",
                "lote_01",
                "--data-dir",
                str(root),
                "--execute",
                "--bucket",
                BUCKET,
            ]
        )
        == 1
    )
    assert capsys.readouterr().err == "SIZE_MISMATCH: facturas.csv\n"
    session.assert_not_called()


def test_identity_is_deterministic(sources, batch):
    root, contract = sources
    specs = contract["batches"]["lote_01"]["files"]
    contract["batches"]["lote_01"]["files"] = dict(reversed(list(specs.items())))
    local.CONTRACT.write_text(json.dumps(contract), encoding="utf-8")
    assert local.inspect_batch(root, "lote_01").sha256 == batch.sha256
    revised_batch = revise_customer_source(sources)
    assert revised_batch.sha256 != batch.sha256


def revise_customer_source(sources):
    root, contract = sources
    content = b"customer_id\n02\n"
    (root / "lotes/lote_01/clientes.csv").write_bytes(content)
    with pytest.raises(local.IngestionError, match="SOURCE_CHECKSUM_MISMATCH"):
        local.inspect_batch(root, "lote_01")
    contract["batches"]["lote_01"]["files"]["clientes.csv"]["sha256"] = local.digest(
        content
    )
    local.CONTRACT.write_text(json.dumps(contract), encoding="utf-8")
    return local.inspect_batch(root, "lote_01")


def aws_client(service):
    return boto3.Session(
        aws_access_key_id="mock-access",
        aws_secret_access_key="mock-secret",
        region_name="us-east-2",
    ).client(service)


def test_dynamo_claim_uses_consistent_read_and_conditional_put(batch, monkeypatch):
    monkeypatch.setattr(cloud, "now_epoch", lambda: STAMP)
    table = (
        boto3.Session(
            aws_access_key_id="mock-access",
            aws_secret_access_key="mock-secret",
            region_name="us-east-2",
        )
        .resource("dynamodb")
        .Table("ceiba-test-batches")
    )
    key = {"batch_id": batch.batch_id, "stage": "landing"}
    name = {"TableName": table.name}
    expected = {
        **key,
        **DESTINATION.attributes(),
        "batch_sha256": batch.sha256,
        "status": "IN_PROGRESS",
        "ingested_at": "2026-12-02T02:00:00+00:00",
        "owner_token": ANY,
        "lease_until": STAMP + cloud.LEASE_SECONDS,
        "attempt": 1,
    }
    with Stubber(table.meta.client) as stub:
        stub.add_response("get_item", {}, {**name, "Key": key, "ConsistentRead": True})
        stub.add_response(
            "put_item",
            {},
            {
                **name,
                "Item": expected,
                "ConditionExpression": "attribute_not_exists(batch_id)",
            },
        )
        assert (
            cloud.BatchControl(table, batch, DESTINATION).claim()["status"]
            == "IN_PROGRESS"
        )
        stub.assert_no_pending_responses()


@pytest.mark.parametrize("outcome", ["success", "412", "409"])
def test_conditional_s3_write_is_verified_with_stubber(monkeypatch, outcome):
    monkeypatch.setattr(cloud.time, "sleep", lambda _: None)
    s3 = aws_client("s3")
    content = b"synthetic"
    sha256 = local.digest(content)
    checksum = checksum_base64(sha256)
    head_args = {**DESTINATION.s3_args(), "Key": "key", "ChecksumMode": "ENABLED"}
    put_args = {
        **DESTINATION.s3_args(),
        "Key": "key",
        "Body": content,
        "ContentLength": len(content),
        "ContentType": "text/csv",
        "IfNoneMatch": "*",
        "ChecksumSHA256": checksum,
        "ServerSideEncryption": "AES256",
    }
    with Stubber(s3) as stub:
        stub.add_client_error("head_object", "404", expected_params=head_args)
        if outcome == "success":
            stub.add_response("put_object", {"VersionId": "v1"}, put_args)
        else:
            stub.add_client_error(
                "put_object",
                outcome,
                http_status_code=int(outcome),
                expected_params=put_args,
            )
        stub.add_response(
            "head_object",
            {
                "VersionId": "v1",
                "ContentLength": len(content),
                "ChecksumSHA256": checksum,
                "ServerSideEncryption": "AES256",
            },
            head_args,
        )
        assert (
            cloud.LandingObjects(s3, DESTINATION).put_or_verify(
                "key",
                content,
                sha256,
                "text/csv",
                verify_only=False,
            )
            == "v1"
        )
        stub.assert_no_pending_responses()


class MemoryTable:
    """Simulate the DynamoDB conditions and retain a history of successful writes."""

    def __init__(self, batch_id="lote_01"):
        self.batch_id = batch_id
        self.item = None
        self.history = []
        self.fail_published = False
        self.lose_published_response = False
        self.before_put = None

    def get_item(self, *, Key, ConsistentRead):
        assert Key == {"batch_id": self.batch_id, "stage": "landing"}
        assert ConsistentRead
        return {"Item": self.item.copy()} if self.item else {}

    def put_item(
        self,
        *,
        Item,
        ConditionExpression,
        ExpressionAttributeValues=None,
        ExpressionAttributeNames=None,
    ):
        if self.before_put:
            self.before_put(Item, ExpressionAttributeValues)
        if ExpressionAttributeValues is None:
            assert ConditionExpression == "attribute_not_exists(batch_id)"
            passed = self.item is None
        else:
            assert ExpressionAttributeNames == {"#status": "status"}
            values = ExpressionAttributeValues
            checks = {
                "status": ":status",
                "batch_sha256": ":fingerprint",
                "owner_token": ":owner",
                "lease_until": ":lease",
                "attempt": ":attempt",
                "destination_bucket": ":bucket",
                "destination_owner": ":destination_owner",
            }
            assert all(k in ConditionExpression for k in checks if k != "status")
            passed = self.item is not None and all(
                self.item.get(field) == values[value] for field, value in checks.items()
            )
            if ":now" in values:
                if "lease_until <= :now" in ConditionExpression:
                    passed = passed and self.item["lease_until"] <= values[":now"]
                else:
                    assert "lease_until > :now" in ConditionExpression
                    passed = passed and self.item["lease_until"] > values[":now"]
        if not passed:
            raise service_error("ConditionalCheckFailedException")
        if Item["status"] == "PUBLISHED" and self.fail_published:
            raise service_error("ServiceUnavailable", 503)
        self.item = Item.copy()
        self.history.append(self.item)
        if Item["status"] == "PUBLISHED" and self.lose_published_response:
            raise ReadTimeoutError(endpoint_url="https://invalid")


class MemoryS3:
    def __init__(self, destination=DESTINATION):
        self.destination = destination
        self.versioning = {"Status": "Enabled"}
        self.objects = {}
        self.puts = Counter()
        self.failed_key = None
        self.timeout_after_write = None
        self.version_mismatch = None

    def get_bucket_versioning(self, **kwargs):
        assert kwargs == self.destination.s3_args()
        return self.versioning

    def head_object(self, *, Bucket, ExpectedBucketOwner, Key, ChecksumMode):
        assert Bucket == self.destination.bucket and ChecksumMode == "ENABLED"
        assert ExpectedBucketOwner == self.destination.owner
        if Key not in self.objects:
            raise service_error("404", 404)
        meta, _ = self.objects[Key]
        return meta.copy()

    def put_object(self, *, Bucket, ExpectedBucketOwner, Key, Body, **args):
        assert Bucket == self.destination.bucket
        assert ExpectedBucketOwner == self.destination.owner
        assert args["IfNoneMatch"] == "*"
        assert args["ChecksumSHA256"] == checksum_base64(local.digest(Body))
        assert Key not in self.objects
        self.puts[Key] += 1
        if self.failed_key == Key:
            raise service_error("SlowDown", 503)
        version = f"v{len(self.objects) + 1}"
        self.objects[Key] = (
            {
                "VersionId": version,
                "ContentLength": len(Body),
                "ChecksumSHA256": args["ChecksumSHA256"],
                "ServerSideEncryption": args["ServerSideEncryption"],
            },
            Body,
        )
        if self.timeout_after_write == Key:
            raise ReadTimeoutError(endpoint_url="https://invalid")
        return {"VersionId": "wrong" if self.version_mismatch == Key else version}


@pytest.fixture
def services(monkeypatch):
    clock = [STAMP]
    monkeypatch.setattr(cloud, "now_epoch", lambda: clock[0])
    monkeypatch.setattr(cloud.time, "sleep", lambda _: None)
    return MemoryS3(), MemoryTable(), clock


@pytest.mark.parametrize("batch_id", ["lote_01", "lote_02"])
def test_published_manifest_matches_juan_contract(sources, services, batch_id):
    s3, _, _ = services
    db = MemoryTable(batch_id)
    batch = local.inspect_batch(sources[0], batch_id)
    result = cloud.publish(batch, DESTINATION, s3, db)
    stored = s3.objects[result["manifest_key"]][1]
    manifest = json.loads(stored)
    assert set(manifest) == {
        "schema_version",
        "contract_version",
        "contract_sha256",
        "batch_id",
        "source_period",
        "stage",
        "status",
        "ingested_at",
        "ingestion_date",
        "batch_sha256",
        "files",
        "totals",
    }
    assert manifest["schema_version"] == "1.0.0"
    assert manifest["contract_version"] == "1.0.0"
    assert stored == local.canonical_json(manifest)
    assert local.digest(stored) == db.item["manifest_sha256"]
    assert manifest["totals"] == {
        "files": len(batch.files),
        "bytes": sum(len(source.content) for source in batch.files),
        "records": 2,
    }
    for file in manifest["files"]:
        expected = {
            "name",
            "s3_key",
            "version_id",
            "format",
            "encoding",
            "size_bytes",
            "records",
            "sha256",
        }
        if file["name"] == "ventas.jsonl":
            expected |= {"detail_records", "payment_records"}
            assert file["detail_records"] == file["payment_records"] == 1
        assert set(file) == expected
        assert (
            file["s3_key"] == f"landing/incremental/lote={batch.number}/{file['name']}"
        )
        assert file["version_id"] == s3.objects[file["s3_key"]][0]["VersionId"]
    assert set(db.history[0]) == {
        "batch_id",
        "stage",
        "status",
        "destination_bucket",
        "destination_owner",
        "batch_sha256",
        "ingested_at",
        "owner_token",
        "lease_until",
        "attempt",
    }
    assert type(db.history[0]["lease_until"]) is int
    assert set(db.item) == {
        "batch_id",
        "stage",
        "status",
        "destination_bucket",
        "destination_owner",
        "batch_sha256",
        "ingested_at",
        "attempt",
        "manifest_key",
        "manifest_version_id",
        "manifest_sha256",
    }


def test_canonical_json_encoding():
    assert local.canonical_json({"z": [2, 1], "accent": "á"}) == (
        b'{"accent":"\\u00e1","z":[2,1]}'
    )


def test_documented_manifest_examples_are_consistent():
    root = Path(__file__).resolve().parents[2]
    docs = (root / "docs/ingestion/incremental-landing.md").read_text(encoding="utf-8")
    examples = re.findall(r"```json\n(.*?)\n```", docs, re.S)
    assert len(examples) == len(local.BATCHES)
    contract = json.loads(local.CONTRACT.read_bytes())
    for batch_id, example in zip(local.BATCHES, examples, strict=True):
        manifest = json.loads(example)
        spec = contract["batches"][batch_id]
        assert manifest["batch_id"] == batch_id
        assert manifest["source_period"] == spec["source_period"]
        assert [file["name"] for file in manifest["files"]] == sorted(spec["files"])
        sources = []
        for file in manifest["files"]:
            name = file["name"]
            nested = {}
            if name == "ventas.jsonl":
                nested = {
                    "detalle": file["detail_records"],
                    "pagos": file["payment_records"],
                }
            source = local.Source(
                name,
                spec["files"][name]["format"],
                bytes(file["size_bytes"]),
                file["sha256"],
                file["records"],
                nested,
            )
            expected_file = {
                **source.metadata(),
                "s3_key": f"landing/incremental/lote={batch_id[-2:]}/{name}",
                "version_id": file["version_id"],
            }
            assert file == expected_file
            assert file["version_id"].startswith("sintetica-")
            sources.append(source)
        batch = local.Batch(
            batch_id,
            spec["source_period"],
            contract["version"],
            manifest["contract_sha256"],
            tuple(sources),
        )
        assert (
            json.loads(
                cloud.manifest_bytes(batch, manifest["ingested_at"], manifest["files"])
            )
            == manifest
        )


@pytest.mark.parametrize("status", ["Suspended", None, "AccessDenied"])
def test_versioning_preflight_blocks_all_writes(batch, status):
    s3 = aws_client("s3")
    db = Mock()
    with Stubber(s3) as stub:
        args = DESTINATION.s3_args()
        if status == "AccessDenied":
            stub.add_client_error(
                "get_bucket_versioning",
                status,
                http_status_code=403,
                expected_params=args,
            )
            code = "BUCKET_VERSIONING_UNVERIFIABLE"
        else:
            response = {"Status": status} if status else {}
            stub.add_response("get_bucket_versioning", response, args)
            code = "BUCKET_VERSIONING_REQUIRED"
        with pytest.raises(local.IngestionError, match=code):
            cloud.publish(batch, DESTINATION, s3, db)
        stub.assert_no_pending_responses()
    assert not db.mock_calls


@pytest.mark.parametrize(
    "outcome", ["409_missing", "412_mismatch", "version_missing", "version_null"]
)
def test_s3_conflicts_and_invalid_versions(monkeypatch, outcome):
    monkeypatch.setattr(cloud.time, "sleep", lambda _: None)
    s3 = aws_client("s3")
    content = b"synthetic"
    digest = local.digest(content)
    checksum = checksum_base64(digest)
    base = {**DESTINATION.s3_args(), "Key": "key"}
    head = {**base, "ChecksumMode": "ENABLED"}
    put = {
        **base,
        "Body": content,
        "ContentLength": len(content),
        "ContentType": "text/csv",
        "IfNoneMatch": "*",
        "ChecksumSHA256": checksum,
        "ServerSideEncryption": "AES256",
    }
    remote = {
        "VersionId": "v1",
        "ContentLength": len(content),
        "ChecksumSHA256": checksum,
        "ServerSideEncryption": "AES256",
    }
    with Stubber(s3) as stub:
        stub.add_client_error("head_object", "404", expected_params=head)
        publisher = cloud.LandingObjects(s3, DESTINATION)
        if outcome == "409_missing":
            stub.add_client_error("put_object", "409", expected_params=put)
            stub.add_client_error("head_object", "404", expected_params=head)
            stub.add_response("put_object", {"VersionId": "v1"}, put)
            stub.add_response("head_object", remote, head)
            assert (
                publisher.put_or_verify(
                    "key", content, digest, "text/csv", verify_only=False
                )
                == "v1"
            )
        else:
            if outcome == "412_mismatch":
                stub.add_client_error("put_object", "412", expected_params=put)
                stub.add_response(
                    "head_object",
                    {**remote, "ChecksumSHA256": "different"},
                    head,
                )
                code = "REMOTE_OBJECT_CONFLICT"
            else:
                response = {"VersionId": "null"} if outcome == "version_null" else {}
                stub.add_response("put_object", response, put)
                code = "MISSING_WRITE_VERSION"
            with pytest.raises(local.IngestionError, match=code):
                publisher.put_or_verify(
                    "key", content, digest, "text/csv", verify_only=False
                )
        stub.assert_no_pending_responses()


@pytest.mark.parametrize("changed_field", ["bucket", "owner", "legacy"])
def test_reservation_cannot_move_after_a_failed_attempt(batch, services, changed_field):
    s3, db, _ = services
    db.fail_published = True
    with pytest.raises(local.IngestionError, match="AWS_TRANSIENT_FAILURE"):
        cloud.publish(batch, DESTINATION, s3, db)
    assert MARKER in s3.objects and db.item["status"] == "FAILED_RETRYABLE"
    changed = DESTINATION
    if changed_field == "legacy":
        del db.item["destination_owner"]
    elif changed_field == "bucket":
        changed = cloud.Destination("ceiba-other-test", OWNER)
    else:
        changed = cloud.Destination(BUCKET, "111111111111")
    destination_s3 = MemoryS3(changed)
    snapshot = db.item.copy()
    steps = len(db.history)
    with pytest.raises(local.IngestionError, match="BATCH_DESTINATION_CONFLICT"):
        cloud.publish(batch, changed, destination_s3, db)
    assert db.item == snapshot
    assert len(db.history) == steps
    assert not destination_s3.puts and not destination_s3.objects


def test_existing_reservation_rejects_different_destination(batch, services):
    _, db, _ = services
    original = cloud.BatchControl(db, batch, DESTINATION).claim()
    mismatch = cloud.Destination("ceiba-other-test", OWNER)
    with pytest.raises(local.IngestionError, match="BATCH_DESTINATION_CONFLICT"):
        cloud.BatchControl(db, batch, mismatch).claim()
    assert db.item == original and len(db.history) == 1


def test_publish_then_verify_is_read_only(batch, services):
    s3, db, clock = services
    first = cloud.publish(batch, DESTINATION, s3, db)
    manifest = json.loads(s3.objects[MARKER][1])
    assert manifest["status"] == db.item["status"] == "PUBLISHED"
    assert manifest["stage"] == "landing"
    assert manifest["schema_version"] == "1.0.0"
    assert manifest["ingestion_date"] == "2026-12-01"
    assert manifest["files"][0]["s3_key"] == "landing/incremental/lote=01/clientes.csv"
    assert manifest["files"][0]["version_id"] == "v1"
    assert manifest["totals"]["records"] == 2
    assert first["manifest_sha256"] == local.digest(s3.objects[MARKER][1])
    assert first["manifest_version_id"] == "v3"
    history = len(db.history)
    clock[0] += 500
    again = cloud.publish(batch, DESTINATION, s3, db)
    assert again == {**first, "status": "ALREADY_PUBLISHED"}
    assert len(db.history) == history
    assert list(s3.puts.values()) == [1, 1, 1]


def test_recover_partial_and_uncertain_write(batch, services):
    s3, db, clock = services
    first = "landing/incremental/lote=01/clientes.csv"
    second = "landing/incremental/lote=01/facturas.csv"
    s3.timeout_after_write = first
    s3.failed_key = second
    with pytest.raises(local.IngestionError, match="S3_RETRY_EXHAUSTED"):
        cloud.publish(batch, DESTINATION, s3, db)
    assert db.item["status"] == "FAILED_RETRYABLE"
    assert set(s3.objects) == {first}
    stamp = db.item["ingested_at"]
    s3.failed_key = None
    clock[0] += 15
    assert cloud.publish(batch, DESTINATION, s3, db)["ingested_at"] == stamp
    assert db.item["attempt"] == 2
    assert s3.puts[first] == 1
    assert s3.puts[MARKER] == 1


def test_recover_manifest_after_failed_dynamo_commit(batch, services):
    s3, db, _ = services
    db.fail_published = True
    with pytest.raises(local.IngestionError, match="AWS_TRANSIENT_FAILURE"):
        cloud.publish(batch, DESTINATION, s3, db)
    assert MARKER in s3.objects and db.item["status"] == "FAILED_RETRYABLE"
    db.fail_published = False
    assert cloud.publish(batch, DESTINATION, s3, db)["status"] == "PUBLISHED"
    assert s3.puts[MARKER] == 1


def test_recover_confirmation_applied_with_response_lost(batch, services):
    s3, db, _ = services
    db.lose_published_response = True
    with pytest.raises(local.IngestionError, match="AWS_TRANSPORT_FAILURE"):
        cloud.publish(batch, DESTINATION, s3, db)
    assert db.item["status"] == "PUBLISHED"
    writes = s3.puts.copy()
    assert cloud.publish(batch, DESTINATION, s3, db)["status"] == "ALREADY_PUBLISHED"
    assert s3.puts == writes


def test_changed_content_does_not_modify_reservation(batch, sources, services):
    s3, db, _ = services
    control = cloud.BatchControl(db, batch, DESTINATION)
    original = control.claim()
    changed = revise_customer_source(sources)
    with pytest.raises(local.IngestionError, match="BATCH_IDENTITY_CONFLICT"):
        cloud.publish(changed, DESTINATION, s3, db)
    assert not s3.puts and db.item == original


@pytest.mark.parametrize(
    "status", ["IN_PROGRESS", "PUBLISHED", "FAILED_RETRYABLE", "BLOCKED"]
)
def test_lease_takeover_prevents_old_owner_updates(batch, services, status):
    _, db, clock = services
    old = cloud.BatchControl(db, batch, DESTINATION)
    new = cloud.BatchControl(db, batch, DESTINATION)
    item = old.claim()
    with pytest.raises(local.IngestionError, match="BATCH_BUSY"):
        new.claim()
    clock[0] = item["lease_until"]
    with pytest.raises(local.IngestionError, match="LEASE_LOST"):
        old.advance(item, status)
    reclaimed = new.claim()
    assert reclaimed["ingested_at"] == item["ingested_at"]
    assert reclaimed["owner_token"] != item["owner_token"]
    # Exercise the conditional write as if the stale process's clock lags.
    clock[0] -= 1
    with pytest.raises(local.IngestionError, match="LEASE_LOST"):
        old.advance(
            item,
            status,
            manifest={}
            if status != "PUBLISHED"
            else {
                "manifest_key": MARKER,
                "manifest_version_id": "v1",
                "manifest_sha256": "synthetic",
            },
        )
    assert db.item == reclaimed


def test_renewed_lease_prevents_takeover_at_old_deadline(batch, services):
    _, db, clock = services
    control = cloud.BatchControl(db, batch, DESTINATION)
    item = control.claim()
    clock[0] += 30
    renewed = control.advance(item)
    assert renewed["owner_token"] == item["owner_token"]
    assert renewed["attempt"] == item["attempt"]
    assert renewed["lease_until"] == item["lease_until"] + 30
    clock[0] = item["lease_until"]
    with pytest.raises(local.IngestionError, match="BATCH_BUSY"):
        cloud.BatchControl(db, batch, DESTINATION).claim()


def test_concurrent_reclaims_use_atomic_owner_and_attempt_check(batch, services):
    _, db, clock = services
    item = cloud.BatchControl(db, batch, DESTINATION).claim()
    clock[0] = item["lease_until"]
    winner = cloud.BatchControl(db, batch, DESTINATION)

    def interleave(*_):
        db.before_put = None
        winner.claim()

    db.before_put = interleave
    with pytest.raises(local.IngestionError, match="CLAIM_RACED"):
        cloud.BatchControl(db, batch, DESTINATION).claim()
    assert db.item["attempt"] == item["attempt"] + 1
    assert db.item["owner_token"] == winner.owner


def test_publish_renews_after_manifest_and_reserves_final_margin(
    batch,
    services,
    monkeypatch,
):
    s3, db, clock = services
    put = s3.put_object

    def delay_manifest(**kwargs):
        if kwargs["Key"] == MARKER:
            clock[0] += cloud.LEASE_SECONDS - cloud.FINAL_COMMIT_MARGIN_SECONDS
        return put(**kwargs)

    observed = []

    def observe(item, values):
        if item["status"] == "PUBLISHED":
            observed.append((db.item["lease_until"], values[":now"]))

    monkeypatch.setattr(s3, "put_object", delay_manifest)
    db.before_put = observe
    cloud.publish(batch, DESTINATION, s3, db)
    assert observed == [
        (
            clock[0] + cloud.LEASE_SECONDS,
            clock[0] + cloud.FINAL_COMMIT_MARGIN_SECONDS,
        )
    ]


def test_expiration_during_head_prevents_s3_write(batch, services, monkeypatch):
    s3, db, clock = services
    head = s3.head_object

    def delayed_head(**kwargs):
        clock[0] = db.item["lease_until"]
        return head(**kwargs)

    monkeypatch.setattr(s3, "head_object", delayed_head)
    with pytest.raises(local.IngestionError, match="LEASE_LOST"):
        cloud.publish(batch, DESTINATION, s3, db)
    assert db.item["status"] == "IN_PROGRESS"
    assert not s3.puts


def test_final_confirmation_rejects_insufficient_margin(batch, services):
    _, db, clock = services
    control = cloud.BatchControl(db, batch, DESTINATION)
    item = control.claim()
    clock[0] = item["lease_until"] - cloud.FINAL_COMMIT_MARGIN_SECONDS
    with pytest.raises(local.IngestionError, match="LEASE_MARGIN_INSUFFICIENT"):
        control.advance(
            item,
            "PUBLISHED",
            min_remaining=cloud.FINAL_COMMIT_MARGIN_SECONDS,
        )
    assert db.item == item and len(db.history) == 1


@pytest.mark.parametrize("takeover", [False, True])
def test_delayed_confirmation_during_expiration(batch, services, takeover):
    s3, db, clock = services
    new_owner = cloud.BatchControl(db, batch, DESTINATION)

    def delay_final_request(item, values):
        if item["status"] == "PUBLISHED":
            assert values[":now"] < db.item["lease_until"]
            clock[0] = db.item["lease_until"] + 1
            db.before_put = None
            if takeover:
                new_owner.claim()

    db.before_put = delay_final_request
    if takeover:
        with pytest.raises(local.IngestionError, match="LEASE_LOST"):
            cloud.publish(batch, DESTINATION, s3, db)
        assert db.item["owner_token"] == new_owner.owner
        assert db.item["status"] == "IN_PROGRESS" and db.item["attempt"] == 2
    else:
        assert cloud.publish(batch, DESTINATION, s3, db)["status"] == "PUBLISHED"
        assert db.item["attempt"] == 1
    assert s3.puts[MARKER] == 1


@pytest.mark.parametrize("target", [MARKER, "landing/incremental/lote=01/clientes.csv"])
def test_missing_published_object_is_not_recreated(batch, services, target):
    s3, db, _ = services
    cloud.publish(batch, DESTINATION, s3, db)
    del s3.objects[target]
    requests = s3.puts.copy()
    snapshot = db.item.copy()
    with pytest.raises(local.IngestionError, match="PUBLISHED_OBJECT_MISSING"):
        cloud.publish(batch, DESTINATION, s3, db)
    assert s3.puts == requests and db.item == snapshot


@pytest.mark.parametrize(
    "field", ["VersionId", "ContentLength", "ChecksumSHA256", "ServerSideEncryption"]
)
def test_published_recheck_rejects_replaced_or_changed_data(batch, services, field):
    s3, db, _ = services
    cloud.publish(batch, DESTINATION, s3, db)
    s3.objects["landing/incremental/lote=01/clientes.csv"][0][field] = "changed"
    with pytest.raises(local.IngestionError, match="CONFLICT"):
        cloud.publish(batch, DESTINATION, s3, db)
    assert db.item["status"] == "PUBLISHED"


def test_initial_version_mismatch_blocks_batch_without_manifest(batch, services):
    s3, db, _ = services
    s3.version_mismatch = "landing/incremental/lote=01/clientes.csv"
    with pytest.raises(local.IngestionError, match="REMOTE_VERSION_CONFLICT"):
        cloud.publish(batch, DESTINATION, s3, db)
    assert db.item["status"] == "BLOCKED"
    assert MARKER not in s3.objects
    with pytest.raises(local.IngestionError, match="BATCH_BLOCKED"):
        cloud.publish(batch, DESTINATION, s3, db)


def test_manifest_version_is_pinned(batch, services):
    s3, db, _ = services
    cloud.publish(batch, DESTINATION, s3, db)
    s3.objects[MARKER][0]["VersionId"] = "another"
    with pytest.raises(
        local.IngestionError, match="PUBLISHED_MANIFEST_VERSION_CONFLICT"
    ):
        cloud.publish(batch, DESTINATION, s3, db)


def test_provider_error_is_sanitized_for_execute(sources, monkeypatch, capsys):
    monkeypatch.setenv("CEIBA_LAKEHOUSE_BUCKET", BUCKET)
    monkeypatch.setenv("CEIBA_LAKEHOUSE_OWNER", OWNER)
    session = Mock(side_effect=service_error("AccessDenied", 403))
    monkeypatch.setattr(boto3, "Session", session)
    assert (
        main(
            [
                "--batch",
                "lote_01",
                "--data-dir",
                str(sources[0]),
                "--execute",
                "--bucket",
                BUCKET,
            ]
        )
        == 1
    )
    assert capsys.readouterr().err == "AWS_REQUEST_REJECTED\n"


def test_historical_manifest_and_upload_regression(tmp_path, monkeypatch):
    from pipelines.ingestion import upload_landing as historical

    # Only shrink the historic fixture's count, keeping the real historic format.
    monkeypatch.setitem(historical.EXPECTED_MANIFESTS, "historical", (1, 1))
    path = tmp_path / "fixture.csv"
    content = b"header\nvalue\n"
    path.write_bytes(content)
    digest = local.digest(content)
    directory = tmp_path / "staging" / "manifests"
    directory.mkdir(parents=True)
    (directory / "historical_test.json").write_text(
        json.dumps(
            {
                "status": "COMPLETED",
                "run_id": "test",
                "total_records": 1,
                "total_tables": 1,
                "tables": [
                    {
                        "table": "fixture",
                        "file": "fixture.csv",
                        "size_bytes": len(content),
                        "sha256": digest,
                        "expected_records": 1,
                        "source_records": 1,
                        "exported_records": 1,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    _, manifest = load_manifest(tmp_path, "historical", "test")
    assert manifest["total_records"] == 1
    s3 = Mock()
    s3.head_object.return_value = {
        "ContentLength": len(content),
        "ChecksumSHA256": checksum_base64(digest),
        "ServerSideEncryption": "AES256",
        "VersionId": "v1",
    }
    key = "landing/fuente=fixture/fecha_ingesta=2026-11-29/fixture.csv"
    assert upload_file(s3, BUCKET, key, path, digest, "text/csv", {}) == {
        "key": key,
        "size_bytes": len(content),
        "sha256": digest,
        "version_id": "v1",
        "status": "UPLOADED",
    }
    assert s3.put_object.call_args.kwargs["IfNoneMatch"] == "*"
