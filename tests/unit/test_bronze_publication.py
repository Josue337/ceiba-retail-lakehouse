import hashlib
import io
import json

import pytest

from scripts.reconcile_bronze_publication import CONTRACT, reconcile


class FakeS3:
    def __init__(self, contract_bytes):
        contract = json.loads(contract_bytes)
        canonical = json.dumps(contract, sort_keys=True, separators=(",", ":")).encode()
        digest = hashlib.sha256(canonical).hexdigest()
        self.objects = {}
        self.checksums = {}
        for name, spec in contract["sources"].items():
            source_key = spec["relative_path"]
            checksum = f"checksum-{name}"
            self.checksums[source_key] = checksum
            prefix = f"bronze/fuente={name}/lote={spec['batch_id']}/"
            self.objects[f"{prefix}part-00000.parquet"] = b"synthetic"
            self.objects[f"{prefix}_published.json"] = json.dumps(
                {
                    "identity": {
                        "contract_sha256": digest,
                        "landing_key": source_key,
                        "landing_checksum_sha256_base64": checksum,
                        "source": name,
                        "batch_id": spec["batch_id"],
                        "expected_records": spec["expected_records"],
                    },
                    "rows": spec["expected_records"],
                    "parquet_uri": f"s3://bucket/{prefix}",
                }
            ).encode()

    def head_object(self, **kwargs):
        return {"ChecksumSHA256": self.checksums[kwargs["Key"]]}

    def get_object(self, **kwargs):
        return {"Body": io.BytesIO(self.objects[kwargs["Key"]])}

    def list_objects_v2(self, **kwargs):
        return {
            "Contents": [
                {"Key": key} for key in self.objects if key.startswith(kwargs["Prefix"])
            ]
        }


def test_all_official_sources_reconcile_from_manifests():
    contract_bytes = CONTRACT.read_bytes()
    report = reconcile(FakeS3(contract_bytes), "bucket", contract_bytes)
    assert report["status"] == "manifest_reconciled"
    assert len(report["sources"]) == 17
    assert report["total_rows"] == 3872647


def test_pilot_reconciles_only_canal_venta():
    contract_bytes = CONTRACT.read_bytes()
    report = reconcile(FakeS3(contract_bytes), "bucket", contract_bytes, "canal_venta")
    assert report["sources"] == {"canal_venta": 4}
    assert report["total_rows"] == 4


def test_unknown_pilot_source_is_rejected():
    contract_bytes = CONTRACT.read_bytes()
    with pytest.raises(ValueError, match="Unknown source"):
        reconcile(FakeS3(contract_bytes), "bucket", contract_bytes, "inventada")


def test_missing_parquet_fails_publication_check():
    contract_bytes = CONTRACT.read_bytes()
    s3 = FakeS3(contract_bytes)
    key = "bronze/fuente=caja/lote=historical/part-00000.parquet"
    del s3.objects[key]
    with pytest.raises(ValueError, match="No Parquet objects published: caja"):
        reconcile(s3, "bucket", contract_bytes)
