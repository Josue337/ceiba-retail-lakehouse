"""Test incremental Bronze manifest contract validation."""

from copy import deepcopy

import pytest

from pipelines.bronze.incremental_manifest import (
    batch_number,
    calculate_batch_sha256,
    expected_bronze_counts,
    expected_source_key,
    load_contract,
    parse_manifest,
    validate_manifest,
)
from pipelines.ingestion.incremental_source import (
    canonical_json,
    digest,
)


def build_manifest(batch_id, contract, contract_sha256):
    """Build a test manifest using the approved inventory."""
    spec = contract["batches"][batch_id]
    entries = []

    for name, source in sorted(spec["files"].items()):
        entry = {
            "name": name,
            "s3_key": expected_source_key(batch_id, name),
            "version_id": f"test-version-{name}",
            "format": source["format"],
            "encoding": contract["encoding"],
            "size_bytes": source["size_bytes"],
            "records": source["records"],
            "sha256": source["sha256"],
        }

        if name == "ventas.jsonl":
            entry["detail_records"] = source["children"]["detalle"]["records"]
            entry["payment_records"] = source["children"]["pagos"]["records"]

        entries.append(entry)

    manifest = {
        "schema_version": "1.0.0",
        "contract_version": contract["version"],
        "contract_sha256": contract_sha256,
        "batch_id": batch_id,
        "source_period": spec["source_period"],
        "stage": "landing",
        "status": "PUBLISHED",
        "ingested_at": "2026-12-02T03:00:00+00:00",
        "ingestion_date": "2026-12-01",
        "files": entries,
        "totals": {
            "files": len(entries),
            "bytes": sum(entry["size_bytes"] for entry in entries),
            "records": sum(entry["records"] for entry in entries),
        },
    }

    manifest["batch_sha256"] = calculate_batch_sha256(manifest)

    return manifest


@pytest.fixture
def contract_data():
    """Load the official local contract."""
    return load_contract()


@pytest.mark.parametrize("batch_id", ["lote_01", "lote_02"])
def test_valid_manifest(batch_id, contract_data):
    contract, contract_sha256 = contract_data

    manifest = build_manifest(batch_id, contract, contract_sha256)
    content = canonical_json(manifest)

    parsed = parse_manifest(content, digest(content))

    assert validate_manifest(parsed, batch_id, contract, contract_sha256) == manifest


@pytest.mark.parametrize(
    ("batch_id", "number"),
    [
        ("lote_01", "01"),
        ("lote_02", "02"),
    ],
)
def test_official_batch_number(batch_id, number):
    assert batch_number(batch_id) == number


@pytest.mark.parametrize("batch_id", ["lote_03", "lote_04", "01", ""])
def test_reject_invalid_official_batch(batch_id):
    with pytest.raises(ValueError):
        batch_number(batch_id)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("schema_version", "2.0.0"),
        ("contract_version", "2.0.0"),
        ("contract_sha256", "a" * 64),
        ("batch_id", "lote_03"),
        ("source_period", "2026-09"),
        ("stage", "bronze"),
        ("status", "IN_PROGRESS"),
        ("ingestion_date", "2026-12-02"),
        ("ingested_at", "2026-12-02T03:00:00"),
        ("batch_sha256", "a" * 64),
    ],
)
def test_reject_invalid_manifest_metadata(field, value, contract_data):
    contract, contract_sha256 = contract_data

    manifest = build_manifest("lote_01", contract, contract_sha256)
    manifest[field] = value

    with pytest.raises(ValueError):
        validate_manifest(manifest, "lote_01", contract, contract_sha256)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("name", "unknown.csv"),
        ("s3_key", "landing/incremental/lote=03/clientes.csv"),
        ("version_id", "null"),
        ("version_id", ""),
        ("format", "jsonl"),
        ("encoding", "ASCII"),
        ("sha256", "a" * 64),
        ("size_bytes", 1),
        ("records", 1),
        ("records", True),
    ],
)
def test_reject_invalid_source_metadata(field, value, contract_data):
    contract, contract_sha256 = contract_data

    manifest = build_manifest("lote_01", contract, contract_sha256)
    manifest["files"][0][field] = value

    with pytest.raises(ValueError):
        validate_manifest(manifest, "lote_01", contract, contract_sha256)


def test_reject_missing_file(contract_data):
    contract, contract_sha256 = contract_data

    manifest = build_manifest("lote_01", contract, contract_sha256)
    manifest["files"].pop()

    with pytest.raises(ValueError):
        validate_manifest(manifest, "lote_01", contract, contract_sha256)


def test_reject_duplicate_file(contract_data):
    contract, contract_sha256 = contract_data

    manifest = build_manifest("lote_01", contract, contract_sha256)
    manifest["files"][1] = deepcopy(manifest["files"][0])

    with pytest.raises(ValueError):
        validate_manifest(manifest, "lote_01", contract, contract_sha256)


def test_reject_wrong_totals(contract_data):
    contract, contract_sha256 = contract_data

    manifest = build_manifest("lote_01", contract, contract_sha256)
    manifest["totals"]["records"] += 1

    with pytest.raises(ValueError):
        validate_manifest(manifest, "lote_01", contract, contract_sha256)


@pytest.mark.parametrize(
    "field",
    ["detail_records", "payment_records"],
)
def test_reject_wrong_nested_counts(field, contract_data):
    contract, contract_sha256 = contract_data

    manifest = build_manifest("lote_02", contract, contract_sha256)
    manifest["files"][1][field] += 1

    with pytest.raises(ValueError):
        validate_manifest(manifest, "lote_02", contract, contract_sha256)


def test_reject_modified_manifest_bytes(contract_data):
    contract, contract_sha256 = contract_data

    manifest = build_manifest("lote_01", contract, contract_sha256)
    content = canonical_json(manifest)

    with pytest.raises(ValueError):
        parse_manifest(content + b" ", digest(content))


def test_reject_noncanonical_json():
    content = b'{"status": "PUBLISHED"}'

    with pytest.raises(ValueError):
        parse_manifest(content, digest(content))


def test_reject_duplicate_json_keys():
    content = b'{"status":"PUBLISHED","status":"BLOCKED"}'

    with pytest.raises(ValueError):
        parse_manifest(content, digest(content))


@pytest.mark.parametrize(
    ("batch_id", "expected"),
    [
        (
            "lote_01",
            {
                "cliente": 2628,
                "factura": 40419,
                "detalle_factura": 151280,
                "pago_factura": 41952,
            },
        ),
        (
            "lote_02",
            {
                "cliente": 2622,
                "factura": 40210,
                "detalle_factura": 150755,
                "pago_factura": 41725,
            },
        ),
    ],
)
def test_expected_bronze_counts(batch_id, expected, contract_data):
    contract, contract_sha256 = contract_data

    manifest = build_manifest(batch_id, contract, contract_sha256)

    validate_manifest(manifest, batch_id, contract, contract_sha256)

    assert expected_bronze_counts(manifest, contract) == expected
