"""Test verified incremental Landing reads without AWS connections."""

from dataclasses import replace
from io import BytesIO
from unittest.mock import Mock

import pytest

from pipelines.bronze.incremental_manifest import (
    calculate_batch_sha256,
    expected_manifest_key,
    expected_source_key,
)
from pipelines.bronze.incremental_reader import (
    LandingReference,
    read_landing_control,
    read_published_batch,
    read_published_manifest,
    read_versioned_object,
)
from pipelines.ingestion.incremental_source import (
    canonical_json,
    digest,
)

BUCKET = "ceiba-test-bucket"
OWNER = "123456789012"
BATCH = "lote_01"
VERSION = "test-version-01"
CONTENT = b"synthetic test content"


@pytest.fixture
def reference():
    """Create a synthetic publication reference."""
    return LandingReference(
        bucket=BUCKET,
        batch_id=BATCH,
        manifest_key=expected_manifest_key("01"),
        manifest_version_id=VERSION,
        manifest_sha256=digest(CONTENT),
    )


@pytest.fixture
def control(reference):
    """Create a simulated DynamoDB publication record."""
    return {
        "batch_id": reference.batch_id,
        "stage": "landing",
        "status": "PUBLISHED",
        "destination_bucket": reference.bucket,
        "destination_owner": OWNER,
        "manifest_key": reference.manifest_key,
        "manifest_version_id": reference.manifest_version_id,
        "manifest_sha256": reference.manifest_sha256,
        "batch_sha256": digest(b"batch identity"),
        "ingested_at": "2026-12-02T03:00:00+00:00",
    }


def object_response(content, version=VERSION):
    """Simulate an S3 versioned object response."""
    return {
        "Body": BytesIO(content),
        "VersionId": version,
        "ContentLength": len(content),
        "ServerSideEncryption": "AES256",
    }


def read_test_object(s3):
    """Read a synthetic object using the production reader."""
    return read_versioned_object(
        s3,
        bucket=BUCKET,
        owner=OWNER,
        key="test/object.csv",
        version_id=VERSION,
        sha256=digest(CONTENT),
        max_bytes=1024,
        expected_size=len(CONTENT),
    )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("batch_id", "lote_03"),
        ("bucket", "s3://invalid-bucket"),
        ("manifest_key", "invalid/manifest.json"),
        ("manifest_version_id", "null"),
        ("manifest_sha256", "invalid"),
    ],
)
def test_reject_invalid_reference(reference, field, value):
    with pytest.raises(ValueError):
        replace(reference, **{field: value})


def test_read_published_control(reference, control):
    table = Mock()
    table.get_item.return_value = {"Item": control}

    assert read_landing_control(table, reference) == control

    table.get_item.assert_called_once_with(
        Key={"batch_id": BATCH, "stage": "landing"},
        ConsistentRead=True,
    )


def test_reject_missing_control(reference):
    table = Mock()
    table.get_item.return_value = {}

    with pytest.raises(ValueError):
        read_landing_control(table, reference)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("status", "IN_PROGRESS"),
        ("status", "BLOCKED"),
        ("status", "FAILED_RETRYABLE"),
        ("stage", "bronze"),
        ("batch_id", "lote_02"),
        ("destination_bucket", "other-bucket"),
        ("destination_owner", "invalid"),
        ("manifest_key", "wrong-key"),
        ("manifest_version_id", "wrong-version"),
        ("manifest_sha256", "a" * 64),
        ("batch_sha256", "invalid"),
    ],
)
def test_reject_invalid_control(reference, control, field, value):
    table = Mock()
    control[field] = value
    table.get_item.return_value = {"Item": control}

    with pytest.raises(ValueError):
        read_landing_control(table, reference)


def test_read_exact_object_version():
    s3 = Mock()
    response = object_response(CONTENT)
    s3.get_object.return_value = response

    assert read_test_object(s3) == CONTENT

    s3.get_object.assert_called_once_with(
        Bucket=BUCKET,
        Key="test/object.csv",
        VersionId=VERSION,
        ExpectedBucketOwner=OWNER,
    )

    assert response["Body"].closed


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("VersionId", "wrong-version"),
        ("ServerSideEncryption", "aws:kms"),
        ("ContentLength", -1),
        ("ContentLength", 2048),
        ("ContentLength", True),
        ("ContentLength", 1),
    ],
)
def test_reject_invalid_object_metadata(field, value):
    s3 = Mock()
    response = object_response(CONTENT)
    response[field] = value
    s3.get_object.return_value = response

    with pytest.raises(ValueError):
        read_test_object(s3)

    assert response["Body"].closed


def test_reject_modified_object_content():
    s3 = Mock()
    modified = b"x" * len(CONTENT)
    response = object_response(modified)
    s3.get_object.return_value = response

    with pytest.raises(ValueError):
        read_test_object(s3)

    assert response["Body"].closed


def test_reject_incomplete_object_content():
    s3 = Mock()
    response = object_response(CONTENT)
    response["Body"] = BytesIO(CONTENT[:-1])
    s3.get_object.return_value = response

    with pytest.raises(ValueError):
        read_test_object(s3)

    assert response["Body"].closed


def test_reject_unpublished_batch_before_s3(reference, control):
    s3 = Mock()
    table = Mock()

    control["status"] = "IN_PROGRESS"
    table.get_item.return_value = {"Item": control}

    with pytest.raises(ValueError):
        read_published_manifest(s3, table, reference)

    s3.get_object.assert_not_called()


@pytest.fixture
def publication(monkeypatch, reference, control):
    """Create a complete synthetic July publication."""
    sources = {
        "clientes.csv": b"synthetic customers",
        "detalle_factura.csv": b"synthetic details",
        "facturas.csv": b"synthetic invoices",
        "pagos_factura.csv": b"synthetic payments",
    }

    tables = {
        "clientes.csv": "cliente",
        "detalle_factura.csv": "detalle_factura",
        "facturas.csv": "factura",
        "pagos_factura.csv": "pago_factura",
    }

    contract_sha256 = digest(b"synthetic contract")

    contract = {
        "version": "1.0.0",
        "encoding": "UTF-8",
        "batches": {
            BATCH: {
                "source_period": "2026-07",
                "files": {
                    name: {
                        "table": tables[name],
                        "format": "csv",
                        "size_bytes": len(content),
                        "records": 1,
                        "sha256": digest(content),
                    }
                    for name, content in sources.items()
                },
            },
        },
    }

    monkeypatch.setattr(
        "pipelines.bronze.incremental_reader.load_contract",
        lambda: (contract, contract_sha256),
    )

    entries = [
        {
            "name": name,
            "s3_key": expected_source_key(BATCH, name),
            "version_id": f"version-{name}",
            "format": "csv",
            "encoding": "UTF-8",
            "size_bytes": len(content),
            "records": 1,
            "sha256": digest(content),
        }
        for name, content in sorted(sources.items())
    ]

    manifest = {
        "schema_version": "1.0.0",
        "contract_version": "1.0.0",
        "contract_sha256": contract_sha256,
        "batch_id": BATCH,
        "source_period": "2026-07",
        "stage": "landing",
        "status": "PUBLISHED",
        "ingested_at": control["ingested_at"],
        "ingestion_date": "2026-12-01",
        "files": entries,
        "totals": {
            "files": len(entries),
            "bytes": sum(len(content) for content in sources.values()),
            "records": len(entries),
        },
    }

    manifest["batch_sha256"] = calculate_batch_sha256(manifest)
    manifest_content = canonical_json(manifest)

    reference = replace(
        reference,
        manifest_sha256=digest(manifest_content),
    )

    control["manifest_sha256"] = reference.manifest_sha256
    control["batch_sha256"] = manifest["batch_sha256"]

    table = Mock()
    table.get_item.return_value = {"Item": control}

    s3 = Mock()
    s3.get_object.side_effect = [
        object_response(manifest_content),
        *[
            object_response(
                sources[entry["name"]],
                entry["version_id"],
            )
            for entry in entries
        ],
    ]

    return s3, table, reference, manifest, sources, control


def test_read_complete_published_batch(publication):
    s3, table, reference, manifest, sources, _ = publication

    actual_manifest, actual_sources = read_published_batch(s3, table, reference)

    assert actual_manifest == manifest
    assert actual_sources == sources
    assert s3.get_object.call_count == 5

    for call, entry in zip(
        s3.get_object.call_args_list[1:],
        manifest["files"],
        strict=True,
    ):
        assert call.kwargs == {
            "Bucket": BUCKET,
            "Key": entry["s3_key"],
            "VersionId": entry["version_id"],
            "ExpectedBucketOwner": OWNER,
        }


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("batch_sha256", "a" * 64),
        ("ingested_at", "2026-12-03T03:00:00+00:00"),
    ],
)
def test_reject_manifest_control_mismatch(publication, field, value):
    s3, table, reference, _, _, control = publication

    control[field] = value

    with pytest.raises(ValueError):
        read_published_batch(s3, table, reference)

    assert s3.get_object.call_count == 1


def test_reject_corrupted_source(publication):
    s3, table, reference, manifest, sources, _ = publication

    first = manifest["files"][0]

    corrupted = b"x" * len(sources[first["name"]])

    s3.get_object.side_effect = [
        object_response(canonical_json(manifest)),
        object_response(corrupted, first["version_id"]),
    ]

    with pytest.raises(ValueError):
        read_published_batch(s3, table, reference)

    assert s3.get_object.call_count == 2
