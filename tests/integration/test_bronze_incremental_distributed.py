"""Test distributed incremental Bronze transformations."""

import csv
import io
import json
from copy import deepcopy
from decimal import Decimal

import pytest

pytest.importorskip(
    "pyspark",
    reason="Run Spark integration tests in the Glue container",
)

from pyspark.sql import SparkSession  # noqa: E402

from pipelines.bronze.historical import CONTRACTS  # noqa: E402
from pipelines.bronze.incremental_distributed import (  # noqa: E402
    read_august_bytes,
    read_csv_bytes,
    transform_verified_batch,
    validate_source_bytes,
)
from pipelines.bronze.incremental_manifest import (  # noqa: E402
    calculate_batch_sha256,
    expected_source_key,
    load_contract,
)
from pipelines.bronze.incremental_transform import (  # noqa: E402
    configure_spark,
    transform_table,
)
from pipelines.bronze.lote_01 import SOURCES  # noqa: E402
from pipelines.ingestion.incremental_source import digest  # noqa: E402

STAMP = "2026-12-02T03:00:00+00:00"


@pytest.fixture(scope="module")
def spark():
    """Start a local Spark session inside the Glue container."""
    session = (
        SparkSession.builder.master("local[2]")
        .appName("ceiba-incremental-distributed-tests")
        .config("spark.ui.enabled", "false")
        .config("spark.sql.shuffle.partitions", "2")
        .getOrCreate()
    )

    session.sparkContext.setLogLevel("ERROR")
    configure_spark(session)

    yield session

    session.stop()


def detail_record():
    """Return a synthetic invoice detail."""
    return {
        "cod_tienda": "00001",
        "prefijo": "FV01",
        "numero": "1",
        "linea": "1",
        "sku": "00000001",
        "cantidad": "1.125",
        "precio_unitario": "1234567890.12",
        "descuento_linea": "",
        "iva_linea": "0.00",
        "total_linea": "999999999999.99",
    }


def csv_content(table, records):
    """Build synthetic CSV bytes using the official column order."""
    stream = io.StringIO(newline="")

    names = [field["name"] for field in CONTRACTS[table]["fields"]]

    writer = csv.DictWriter(
        stream,
        fieldnames=names,
        lineterminator="\n",
    )

    writer.writeheader()
    writer.writerows(records)

    return stream.getvalue().encode("utf-8")


def test_csv_distributed_precision_and_metadata(spark):
    content = csv_content(
        "detalle_factura",
        [detail_record(), detail_record()],
    )

    raw = read_csv_bytes(
        spark,
        content,
        "detalle_factura",
        "detalle_factura.csv",
        2,
    )

    assert raw.rdd.getNumPartitions() == 4

    result = transform_table(
        raw,
        "detalle_factura",
        "01",
        STAMP,
    )

    rows = result.collect()

    assert len(rows) == 2

    first = rows[0]

    assert first["cod_tienda"] == "00001"
    assert first["sku"] == "00000001"
    assert first["cantidad"] == Decimal("1.125")
    assert first["precio_unitario"] == Decimal("1234567890.12")
    assert first["total_linea"] == Decimal("999999999999.99")
    assert first["descuento_linea"] is None

    assert first["_origen"] == "archivo"
    assert first["_fuente"] == "detalle_factura"
    assert first["_lote"] == "01"
    assert first["_fecha_ingesta"] is not None

    assert len(first["_hash_registro"]) == 64
    assert first["_hash_registro"] == rows[1]["_hash_registro"]


def test_reject_csv_count_mismatch(spark):
    content = csv_content(
        "detalle_factura",
        [detail_record()],
    )

    with pytest.raises(ValueError, match="count mismatch"):
        read_csv_bytes(
            spark,
            content,
            "detalle_factura",
            "detalle_factura.csv",
            2,
        )


def test_reject_invalid_decimal_scale(spark):
    record = detail_record()
    record["cantidad"] = "1.1234"

    content = csv_content(
        "detalle_factura",
        [record],
    )

    raw = read_csv_bytes(
        spark,
        content,
        "detalle_factura",
        "detalle_factura.csv",
        1,
    )

    with pytest.raises(ValueError, match="conversion errors"):
        transform_table(
            raw,
            "detalle_factura",
            "01",
            STAMP,
        )


def camel(name):
    """Convert a source field name to JSONL naming."""
    first, *rest = name.split("_")
    return first + "".join(part.capitalize() for part in rest)


def test_jsonl_independent_child_arrays(spark):
    customer = {camel(field["name"]): None for field in CONTRACTS["cliente"]["fields"]}

    invoice = {camel(field["name"]): None for field in CONTRACTS["factura"]["fields"]}

    invoice.update(
        {
            "codTienda": "00001",
            "prefijo": "FV02",
            "numero": "1",
            "fechaHora": "2026-08-01T00:00:00Z",
            "codCanal": "WEB",
            "subtotal": "10.00",
            "descuento": "0.00",
            "iva": "0.00",
            "total": "10.00",
            "estado": "E",
            "updatedAt": "2026-08-01T00:00:00Z",
        }
    )

    invoice["detalle"] = [
        {
            "linea": str(number),
            "sku": "SKU1",
            "cantidad": "1",
            "precioUnitario": "5.00",
            "descuentoLinea": None,
            "ivaLinea": "0.00",
            "totalLinea": "5.00",
        }
        for number in (1, 2)
    ]

    invoice["pagos"] = [
        {
            "secuencia": str(number),
            "codMedioPago": "TDB",
            "valor": "5.00",
            "franquicia": None,
            "cuotas": None,
            "numAutorizacion": None,
        }
        for number in (1, 2)
    ]

    sources = {
        "clientes.jsonl": (json.dumps(customer) + "\n").encode("utf-8"),
        "ventas.jsonl": (json.dumps(invoice) + "\n").encode("utf-8"),
    }

    specs = {
        "clientes.jsonl": {
            "table": "cliente",
        },
        "ventas.jsonl": {
            "table": "factura",
            "children": {
                "detalle": {
                    "table": "detalle_factura",
                },
                "pagos": {
                    "table": "pago_factura",
                },
            },
        },
    }

    tables = read_august_bytes(
        spark,
        sources,
        specs,
    )

    assert tables["cliente"].count() == 1
    assert tables["factura"].count() == 1
    assert tables["detalle_factura"].count() == 2
    assert tables["pago_factura"].count() == 2

    details = transform_table(
        tables["detalle_factura"],
        "detalle_factura",
        "02",
        STAMP,
    )

    payments = transform_table(
        tables["pago_factura"],
        "pago_factura",
        "02",
        STAMP,
    )

    assert sum(row["total_linea"] for row in details.collect()) == Decimal("10.00")

    assert sum(row["valor"] for row in payments.collect()) == Decimal("10.00")


def test_reject_modified_source_bytes():
    sources = {
        "clientes.csv": b"original customers",
        "detalle_factura.csv": b"original details",
        "facturas.csv": b"original invoices",
        "pagos_factura.csv": b"original payments",
    }

    manifest = {
        "batch_id": "lote_01",
        "files": [
            {
                "name": name,
                "size_bytes": len(content),
                "sha256": digest(content),
            }
            for name, content in sources.items()
        ],
    }

    validate_source_bytes(sources, manifest)

    sources["clientes.csv"] = b"x" * len(sources["clientes.csv"])

    with pytest.raises(ValueError, match="checksum"):
        validate_source_bytes(sources, manifest)


def synthetic_record(table):
    """Build a valid synthetic record from the Bronze schema."""
    record = {}

    for field in CONTRACTS[table]["fields"]:
        name = field["name"]
        kind = field["spark_type"]

        if field["nullable"]:
            value = None
        elif kind == "string":
            value = "TEST"
        elif kind == "timestamp":
            value = "2026-07-01T00:00:00Z"
        elif kind == "date":
            value = "2026-07-01"
        elif kind == "boolean":
            value = "true"
        else:
            value = "1"

        record[name] = value

    return record


def synthetic_sources(batch_id):
    """Build complete synthetic July or August sources."""
    records = {table: synthetic_record(table) for table in SOURCES.values()}

    records["detalle_factura"] = detail_record()

    invoice_key = CONTRACTS["factura"]["business_key"]

    for table in ("factura", "pago_factura"):
        for name in invoice_key:
            records[table][name] = records["detalle_factura"][name]

    if batch_id == "lote_01":
        return {
            filename: csv_content(table, [records[table]])
            for filename, table in SOURCES.items()
        }

    customer = {camel(name): value for name, value in records["cliente"].items()}

    invoice = {camel(name): value for name, value in records["factura"].items()}

    invoice["detalle"] = [
        {
            camel(name): value if value != "" else None
            for name, value in records["detalle_factura"].items()
            if name not in invoice_key
        }
    ]

    invoice["pagos"] = [
        {
            camel(name): value
            for name, value in records["pago_factura"].items()
            if name not in invoice_key
        }
    ]

    return {
        "clientes.jsonl": (json.dumps(customer) + "\n").encode("utf-8"),
        "ventas.jsonl": (json.dumps(invoice) + "\n").encode("utf-8"),
    }


def synthetic_publication(monkeypatch, batch_id):
    """Build a test-only contract and matching manifest."""
    original, _ = load_contract()
    contract = deepcopy(original)

    sources = synthetic_sources(batch_id)

    spec = contract["batches"][batch_id]
    entries = []

    for name, content in sorted(sources.items()):
        source = spec["files"][name]

        source["size_bytes"] = len(content)
        source["records"] = 1
        source["sha256"] = digest(content)

        entry = {
            "name": name,
            "s3_key": expected_source_key(batch_id, name),
            "version_id": f"synthetic-{name}",
            "format": source["format"],
            "encoding": contract["encoding"],
            "size_bytes": len(content),
            "records": 1,
            "sha256": digest(content),
        }

        if name == "ventas.jsonl":
            source["children"]["detalle"]["records"] = 1
            source["children"]["pagos"]["records"] = 1

            entry["detail_records"] = 1
            entry["payment_records"] = 1

        entries.append(entry)

    contract_sha256 = digest(b"synthetic integration contract")

    monkeypatch.setattr(
        "pipelines.bronze.incremental_distributed.load_contract",
        lambda: (contract, contract_sha256),
    )

    manifest = {
        "schema_version": "1.0.0",
        "contract_version": contract["version"],
        "contract_sha256": contract_sha256,
        "batch_id": batch_id,
        "source_period": spec["source_period"],
        "stage": "landing",
        "status": "PUBLISHED",
        "ingested_at": STAMP,
        "ingestion_date": "2026-12-01",
        "files": entries,
        "totals": {
            "files": len(entries),
            "bytes": sum(len(content) for content in sources.values()),
            "records": len(entries),
        },
    }

    manifest["batch_sha256"] = calculate_batch_sha256(manifest)

    return manifest, sources


@pytest.mark.parametrize("batch_id", ["lote_01", "lote_02"])
def test_transform_complete_batch(spark, monkeypatch, batch_id):
    manifest, sources = synthetic_publication(
        monkeypatch,
        batch_id,
    )

    tables = transform_verified_batch(
        spark,
        manifest,
        sources,
    )

    assert set(tables) == {
        "cliente",
        "factura",
        "detalle_factura",
        "pago_factura",
    }

    for table, dataframe in tables.items():
        rows = dataframe.collect()

        assert len(rows) == 1
        assert rows[0]["_fuente"] == table
        assert rows[0]["_origen"] == "archivo"
        assert rows[0]["_lote"] == batch_id.removeprefix("lote_")
        assert rows[0]["_fecha_ingesta"] is not None
        assert len(rows[0]["_hash_registro"]) == 64

    detail = tables["detalle_factura"].first()

    assert detail["cantidad"] == Decimal("1.125")
    assert detail["precio_unitario"] == Decimal("1234567890.12")
    assert detail["descuento_linea"] is None


def test_reject_complete_batch_missing_source(monkeypatch):
    manifest, sources = synthetic_publication(
        monkeypatch,
        "lote_01",
    )

    del sources["clientes.csv"]

    with pytest.raises(ValueError, match="inventory"):
        transform_verified_batch(None, manifest, sources)


def test_reject_complete_batch_extra_source(monkeypatch):
    manifest, sources = synthetic_publication(
        monkeypatch,
        "lote_01",
    )

    sources["unexpected.csv"] = b"unexpected"

    with pytest.raises(ValueError, match="inventory"):
        transform_verified_batch(None, manifest, sources)


def test_reject_complete_batch_invalid_manifest(monkeypatch):
    manifest, sources = synthetic_publication(
        monkeypatch,
        "lote_02",
    )

    manifest["status"] = "IN_PROGRESS"

    with pytest.raises(ValueError, match="metadata mismatch"):
        transform_verified_batch(None, manifest, sources)


def test_reject_complete_batch_wrong_counts(monkeypatch):
    manifest, sources = synthetic_publication(
        monkeypatch,
        "lote_02",
    )

    manifest["totals"]["records"] += 1

    with pytest.raises(ValueError):
        transform_verified_batch(None, manifest, sources)


def test_reject_reserved_batch():
    with pytest.raises(ValueError):
        transform_verified_batch(
            None,
            {"batch_id": "lote_03"},
            {},
        )
