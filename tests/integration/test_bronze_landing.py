"""Offline compatibility checks for the official Landing handoff and Glue 5.0."""

import csv
import io
import os
import subprocess
import sys
from datetime import datetime
from decimal import Decimal

import pytest

pytest.importorskip("pyspark", reason="Run Spark tests in the Glue container")

from botocore.exceptions import ClientError  # noqa: E402
from pyspark.sql import SparkSession  # noqa: E402
from pyspark.sql.types import StringType, StructField, StructType  # noqa: E402

from pipelines.bronze import landing  # noqa: E402
from scripts.build_bronze_glue_bundle import build  # noqa: E402


@pytest.fixture(scope="module")
def spark():
    session = (
        SparkSession.builder.master("local[2]")
        .appName("ceiba-landing-tests")
        .config("spark.ui.enabled", "false")
        .getOrCreate()
    )
    session.sparkContext.setLogLevel("ERROR")
    assert session.version.startswith("3.5.4")
    yield session
    session.stop()


def write_source(path, spec, values):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow([column["name"] for column in spec["columns"]])
        writer.writerow(
            [values.get(column["name"], r"\N") for column in spec["columns"]]
        )


def test_official_contract_reconciles_with_typed_historical_schema():
    contract, digest = landing.load_contract()
    assert len(digest) == 64
    assert len(contract["sources"]) == contract["total_sources"] == 17
    assert sum(s["expected_records"] for s in contract["sources"].values()) == 3872647
    assert {s["batch_id"] for s in contract["sources"].values()} == {
        "historical",
        "catalogs",
    }


def test_glue_job_arguments_are_accepted():
    args = landing.parse_args(
        [
            "--JOB_NAME",
            "ceiba-bronze",
            "--TempDir",
            "s3://test-bucket/temp/",
            "--bucket",
            "test-bucket",
            "--source",
            "factura",
        ]
    )
    assert (args.bucket, args.source) == ("test-bucket", "factura")


def test_glue_bundle_loads_contracts_from_zip(tmp_path):
    bundle = build(tmp_path / "bundle")
    assert len(bundle["library_zip_sha256"]) == 64
    code = (
        "from pipelines.bronze.landing import load_contract; "
        "from pipelines.bronze.historical import CONTRACTS; "
        "assert len(CONTRACTS) == 14; "
        "assert load_contract()[0]['total_sources'] == 17; "
        "print(load_contract()[1])"
    )
    env = {**os.environ, "PYTHONPATH": bundle["library_zip"]}
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == landing.load_contract()[1]


def test_official_csv_null_decimal_timestamp_and_metadata(spark, tmp_path):
    contract, _ = landing.load_contract()
    spec = contract["sources"]["factura"]
    path = tmp_path / "factura.csv"
    write_source(
        path,
        spec,
        {
            "cod_tienda": "BOG001",
            "prefijo": "FV",
            "numero": "1",
            "fecha_hora": "2026-11-29 18:30:00-05",
            "updated_at": "2026-11-29 18:30:00-05",
            "num_caja": "1",
            "cod_canal": "1",
            "subtotal": "1234567890.12",
            "descuento": "0.00",
            "iva": "0.00",
            "total": "1234567890.12",
            "estado": "E",
        },
    )
    raw = landing.read_landing(spark, str(path), contract, spec)
    assert raw.first().cufe is None
    result = landing.transform(spark, raw, "factura", spec, "2026-11-29")
    row = result.first()
    assert row.fecha_hora == datetime(2026, 11, 29, 23, 30)
    assert row.updated_at == datetime(2026, 11, 29, 23, 30)
    assert row.total == Decimal("1234567890.12")
    assert row._origen == "neon"
    assert row._lote == "historical"
    assert row._fecha_ingesta.isoformat() == "2026-11-29"
    assert len(row._hash_registro) == 64
    assert result.count() == 1


@pytest.mark.parametrize(
    ("name", "values", "key", "expected"),
    [
        (
            "divipola_geografia",
            {"codigo_departamento": "05", "codigo_municipio": "05001"},
            "codigo_municipio",
            "05001",
        ),
        (
            "festivos_colombia",
            {"fecha": "2026-01-01", "nombre_del_festivo": "Año Nuevo"},
            "nombre_del_festivo",
            "Año Nuevo",
        ),
        (
            "metas_venta",
            {"codigo_tienda": "BOG025", "sep_26": "1234567890.12"},
            "sep_26",
            "1234567890.12",
        ),
    ],
)
def test_all_catalogs_keep_contract_columns_and_rows(
    spark, tmp_path, name, values, key, expected
):
    contract, _ = landing.load_contract()
    spec = contract["sources"][name]
    path = tmp_path / f"{name}.csv"
    write_source(path, spec, values)
    raw = landing.read_landing(spark, str(path), contract, spec)
    result = landing.transform(spark, raw, name, spec, "2026-11-29")
    assert result.count() == 1
    row = result.first()
    assert row[key] == expected
    assert row._lote == "catalogs"
    assert row._origen == "archivo"
    assert len(row._hash_registro) == 64
    assert result.columns == [column["name"] for column in spec["columns"]] + [
        "_hash_registro",
        "_origen",
        "_fuente",
        "_lote",
        "_fecha_ingesta",
    ]


class FakeS3:
    def __init__(self):
        self.objects = {}
        self.writes = []

    def head_object(self, **kwargs):
        if kwargs["Key"].startswith("bronze/") and kwargs["Key"] not in self.objects:
            raise ClientError({"Error": {"Code": "404"}}, "HeadObject")
        return {"ChecksumSHA256": "verified-source-checksum"}

    def list_objects_v2(self, **kwargs):
        keys = [key for key in self.objects if key.startswith(kwargs["Prefix"])]
        return {"Contents": [{"Key": key} for key in keys[: kwargs["MaxKeys"]]]}

    def get_object(self, **kwargs):
        key = kwargs["Key"]
        if key not in self.objects:
            raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")
        return {"Body": io.BytesIO(self.objects[key])}

    def put_object(self, **kwargs):
        assert kwargs["ServerSideEncryption"] == "AES256"
        assert "IfNoneMatch" not in kwargs
        self.objects[kwargs["Key"]] = kwargs["Body"]
        self.writes.append(kwargs["Key"])


class FakeData:
    schema = StructType([StructField("value", StringType(), True)])

    def __init__(self, s3=None, rows=1):
        self.s3 = s3
        self.rows = rows
        self.write = self

    def cache(self):
        return self

    def unpersist(self):
        return self

    def count(self):
        return self.rows

    def exceptAll(self, other):
        return FakeData(rows=0)

    def limit(self, count):
        return self

    def mode(self, mode):
        assert mode == "errorifexists"
        return self

    def parquet(self, uri):
        assert uri == "s3://test-bucket/bronze/fuente=canal_venta/lote=historical/"
        if self.s3 is not None:
            self.s3.objects[
                "bronze/fuente=canal_venta/lote=historical/part-0.parquet"
            ] = b"data"


class FakeSpark:
    def __init__(self):
        self.read = self

    def parquet(self, uri):
        return FakeData()


def test_s3_publication_marker_and_idempotent_retry(monkeypatch):
    contract, digest = landing.load_contract()
    spec = {**contract["sources"]["canal_venta"], "expected_records": 1}
    s3 = FakeS3()
    data = FakeData(s3)
    monkeypatch.setattr(landing, "read_landing", lambda *args: data)
    monkeypatch.setattr(landing, "transform", lambda *args: data)
    args = (FakeSpark(), s3, "test-bucket", "canal_venta", spec, contract, digest)
    assert landing.publish_source(*args)["status"] == "processed"
    assert s3.writes == ["bronze/fuente=canal_venta/lote=historical/_published.json"]
    assert landing.publish_source(*args)["status"] == "already_processed"
    assert len(s3.writes) == 1

    changed = {**spec, "expected_records": 2}
    with pytest.raises(ValueError, match="Published source differs"):
        landing.publish_source(
            FakeSpark(), s3, "test-bucket", "canal_venta", changed, contract, digest
        )


def test_count_mismatch_never_publishes(monkeypatch):
    contract, digest = landing.load_contract()
    spec = {**contract["sources"]["canal_venta"], "expected_records": 2}
    monkeypatch.setattr(landing, "read_landing", lambda *args: FakeData())
    s3 = FakeS3()
    with pytest.raises(ValueError, match="Landing count mismatch"):
        landing.publish_source(
            FakeSpark(), s3, "test-bucket", "canal_venta", spec, contract, digest
        )
    assert not s3.writes


def test_completed_parquet_without_marker_is_reverified(monkeypatch):
    contract, digest = landing.load_contract()
    spec = {**contract["sources"]["canal_venta"], "expected_records": 1}
    s3 = FakeS3()
    prefix = "bronze/fuente=canal_venta/lote=historical/"
    s3.objects[f"{prefix}part-0.parquet"] = b"data"
    monkeypatch.setattr(landing, "read_landing", lambda *args: FakeData())
    monkeypatch.setattr(landing, "transform", lambda *args: FakeData())
    with pytest.raises(ValueError, match="needs review"):
        landing.publish_source(
            FakeSpark(), s3, "test-bucket", "canal_venta", spec, contract, digest
        )
    report = landing.publish_source(
        FakeSpark(),
        s3,
        "test-bucket",
        "canal_venta",
        spec,
        contract,
        digest,
        resume_existing=True,
    )
    assert report == {"source": "canal_venta", "status": "processed", "rows": 1}
    assert s3.writes == [f"{prefix}_published.json"]


def test_different_parquet_stays_unpublished(monkeypatch):
    contract, digest = landing.load_contract()
    spec = {**contract["sources"]["canal_venta"], "expected_records": 1}
    s3 = FakeS3()
    s3.objects["bronze/fuente=canal_venta/lote=historical/part-0.parquet"] = b"data"
    monkeypatch.setattr(landing, "read_landing", lambda *args: FakeData())

    class DifferentData(FakeData):
        def exceptAll(self, other):
            return FakeData(rows=1)

    monkeypatch.setattr(landing, "transform", lambda *args: DifferentData())
    with pytest.raises(ValueError, match="data differs"):
        landing.publish_source(
            FakeSpark(),
            s3,
            "test-bucket",
            "canal_venta",
            spec,
            contract,
            digest,
            resume_existing=True,
        )
    assert not s3.writes


def test_recovery_rejects_all_sources():
    with pytest.raises(SystemExit):
        landing.parse_args(["--bucket", "test-bucket", "--resume-existing"])


def test_parquet_nullability_does_not_block_matching_data(monkeypatch):
    contract, digest = landing.load_contract()
    spec = {**contract["sources"]["canal_venta"], "expected_records": 1}
    s3 = FakeS3()
    prefix = "bronze/fuente=canal_venta/lote=historical/"
    s3.objects[f"{prefix}part-0.parquet"] = b"data"
    monkeypatch.setattr(landing, "read_landing", lambda *args: FakeData())

    class NonNullableData(FakeData):
        schema = StructType([StructField("value", StringType(), False)])

    monkeypatch.setattr(landing, "transform", lambda *args: NonNullableData())
    report = landing.publish_source(
        FakeSpark(),
        s3,
        "test-bucket",
        "canal_venta",
        spec,
        contract,
        digest,
        resume_existing=True,
    )
    assert report["rows"] == 1
    assert s3.writes == [f"{prefix}_published.json"]
