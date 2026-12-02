"""Validate the historical versioned input contract without Spark or AWS."""

import hashlib
import json
import sys
from importlib.resources import files
from types import SimpleNamespace

import pytest

from pipelines.silver.historical_inventory import validate_inventory


@pytest.fixture
def inventory(monkeypatch):
    contract = json.loads(
        files("pipelines.ingestion")
        .joinpath("schemas/landing_contract.json")
        .read_bytes()
    )
    canonical = json.dumps(contract, sort_keys=True, separators=(",", ":")).encode()
    digest = hashlib.sha256(canonical).hexdigest()
    monkeypatch.setitem(
        sys.modules,
        "pipelines.bronze.landing",
        SimpleNamespace(load_contract=lambda: (contract, digest)),
    )
    return {
        "schema_version": "1.0.0",
        "stage": "bronze-historical-inventory",
        "contract_sha256": digest,
        "sources": {
            name: {
                "rows": spec["expected_records"],
                "objects": [
                    {
                        "key": (
                            f"bronze/fuente={name}/lote={spec['batch_id']}/"
                            "part-0.snappy.parquet"
                        ),
                        "version_id": "synthetic-version",
                        "etag": '"' + "1" * 32 + '"',
                        "size_bytes": 1024,
                    }
                ],
            }
            for name, spec in contract["sources"].items()
        },
    }


def test_requires_all_exact_sources_and_accepts_spark_filenames(inventory):
    assert validate_inventory(inventory) == inventory["sources"]
    del inventory["sources"]["zona_comercial"]
    with pytest.raises(ValueError, match="historical Bronze inventory"):
        validate_inventory(inventory)


@pytest.mark.parametrize(
    ("patch", "message"),
    [
        ({"version_id": "null"}, "version"),
        ({"size_bytes": True}, "historical object metadata"),
        (
            {"key": "bronze/fuente=factura/lote=02/part-0.parquet"},
            "historical object metadata",
        ),
    ],
)
def test_rejects_invalid_object_metadata(inventory, patch, message):
    inventory["sources"]["factura"]["objects"][0].update(patch)
    with pytest.raises(ValueError, match=message):
        validate_inventory(inventory)


def test_rejects_duplicate_physical_objects(inventory):
    objects = inventory["sources"]["factura"]["objects"]
    objects.append(dict(objects[0], version_id="another-version"))
    with pytest.raises(ValueError, match="historical object metadata"):
        validate_inventory(inventory)
