import csv
from decimal import Decimal

import pytest

pytest.importorskip(
    "pyspark", reason="Run Spark integration tests in the Glue container"
)

from pyspark.sql import SparkSession  # noqa: E402

from pipelines.bronze.historical import (  # noqa: E402
    CONTRACTS,
    add_metadata,
    process_table,
    read_source,
    type_source,
)
from pipelines.bronze.lote_01 import process as process_july  # noqa: E402
from pipelines.bronze.lote_02 import (  # noqa: E402
    SALES_SCHEMA,
    flatten_child,
    flatten_invoice,
)


@pytest.fixture(scope="module")
def spark():
    session = (
        SparkSession.builder.master("local[2]")
        .appName("ceiba-tests")
        .config("spark.sql.shuffle.partitions", "2")
        .config("spark.ui.enabled", "false")
        .getOrCreate()
    )
    session.conf.set("spark.sql.session.timeZone", "UTC")
    session.sparkContext.setLogLevel("ERROR")
    assert session.version.startswith("3.5.4")
    yield session
    session.stop()


def csv_file(tmp_path, table, rows):
    source = tmp_path / "input" / f"{table}.csv"
    source.parent.mkdir(exist_ok=True)
    with source.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow([f["name"] for f in CONTRACTS[table]["fields"]])
        writer.writerows(rows)
    return source


def detail(**overrides):
    values = {
        "cod_tienda": "00001",
        "prefijo": "FV01",
        "numero": "1",
        "linea": "1",
        "sku": "00000001",
        "cantidad": "1.125",
        "precio_unitario": "1234567890.12",
        "descuento_linea": "\\N",
        "iva_linea": "0.00",
        "total_linea": "999999999999.99",
    }
    values.update(overrides)
    return list(values.values())


def test_decimal_null_keys_and_no_deduplication(spark, tmp_path):
    source = csv_file(tmp_path, "detalle_factura", [detail(), detail()])
    raw = read_source(spark, source, "detalle_factura")
    typed = type_source(raw, "detalle_factura")
    rows = typed.collect()
    assert len(rows) == 2
    assert rows[0].precio_unitario == Decimal("1234567890.12")
    assert rows[0].total_linea == Decimal("999999999999.99")
    assert rows[0].cantidad == Decimal("1.125")
    assert rows[0].descuento_linea is None
    assert rows[0].cod_tienda == "00001"
    first = add_metadata(typed, "detalle_factura", "2026-11-29T00:00:00Z").first()
    later = add_metadata(typed, "detalle_factura", "2026-11-30T00:00:00Z").first()
    assert first._hash_registro == later._hash_registro


@pytest.mark.parametrize(
    "change",
    [
        {"precio_unitario": "1.001"},
        {"precio_unitario": "10000000000.00"},
        {"numero": "no-number"},
        {"cod_tienda": "\\N"},
    ],
)
def test_rejects_lossy_or_invalid_values(spark, tmp_path, change):
    source = csv_file(tmp_path, "detalle_factura", [detail(**change)])
    with pytest.raises(ValueError, match="conversion errors"):
        process_table(
            spark, source, tmp_path / "out", "detalle_factura", "2026-11-29T00:00:00Z"
        )
    assert not (tmp_path / "out/fuente=detalle_factura/lote=historical").exists()


def test_idempotence_conflicts_and_corruption(spark, tmp_path):
    source = csv_file(tmp_path, "detalle_factura", [detail()])
    out = tmp_path / "out"
    args = (spark, source, out, "detalle_factura", "2026-11-29T00:00:00Z")
    first = process_table(*args)
    assert first["input_rows"] == first["output_rows"] == 1
    assert process_table(*args)["status"] == "already_processed"
    parquet = next(out.rglob("*.parquet"))
    with parquet.open("ab") as stream:
        stream.write(b"corruption")
    with pytest.raises(ValueError, match="integrity failure"):
        process_table(*args)


def test_changed_input_does_not_overwrite(spark, tmp_path):
    source = csv_file(tmp_path, "detalle_factura", [detail()])
    args = (spark, source, tmp_path / "out", "detalle_factura", "2026-11-29T00:00:00Z")
    original = process_table(*args)
    csv_file(tmp_path, "detalle_factura", [detail(numero="2")])
    with pytest.raises(ValueError, match="Existing batch differs"):
        process_table(*args)
    assert original["input_rows"] == 1


def test_csv_structure_and_reserved_batch(spark, tmp_path):
    source = csv_file(tmp_path, "detalle_factura", [detail() + ["extra"]])
    with pytest.raises(ValueError, match="CSV width"):
        read_source(spark, source, "detalle_factura")
    with pytest.raises(ValueError, match="reserved"):
        process_table(
            spark,
            tmp_path / "lote_03/file.csv",
            tmp_path / "out",
            "factura",
            "2026-11-29T00:00:00Z",
        )


def test_july_csv_preserves_rows_and_is_idempotent(spark, tmp_path):
    source = csv_file(
        tmp_path,
        "detalle_factura",
        [detail(descuento_linea=""), detail(descuento_linea="")],
    )
    args = (
        spark,
        source,
        tmp_path / "out",
        "detalle_factura",
        "2026-07-31T23:00:00-05:00",
    )
    first = process_july(*args)
    assert first["input_rows"] == first["output_rows"] == 2
    assert process_july(*args)["status"] == "already_processed"
    parquet = spark.read.parquet(str(tmp_path / "out/fuente=detalle_factura/lote=01"))
    assert parquet.count() == 2
    assert parquet.first().descuento_linea is None
    assert parquet.first().precio_unitario == Decimal("1234567890.12")
    assert parquet.select("_lote").first()[0] == "01"


def test_august_expands_details_and_payments_separately(spark, tmp_path):
    import json

    sale = {
        "codTienda": "00001",
        "prefijo": "FV02",
        "numero": 1,
        "cufe": None,
        "fechaHora": "2026-08-01T00:00:00Z",
        "numCaja": None,
        "codCanal": "WEB",
        "clienteTipoDoc": None,
        "clienteNumDoc": None,
        "subtotal": 10.0,
        "descuento": 0.0,
        "iva": 0.0,
        "total": 10.0,
        "estado": "E",
        "updatedAt": "2026-08-01T00:00:00Z",
        "detalle": [
            {
                "linea": i,
                "sku": "SKU1",
                "cantidad": 1.0,
                "precioUnitario": 5.0,
                "descuentoLinea": None,
                "ivaLinea": 0.0,
                "totalLinea": 5.0,
            }
            for i in (1, 2)
        ],
        "pagos": [
            {
                "secuencia": i,
                "codMedioPago": "TDB",
                "valor": 5.0,
                "franquicia": None,
                "cuotas": None,
                "numAutorizacion": None,
            }
            for i in (1, 2)
        ],
    }
    source = tmp_path / "sales.jsonl"
    source.write_text(json.dumps(sale) + "\n")
    sales = spark.read.schema(SALES_SCHEMA).json(str(source))
    invoices = type_source(flatten_invoice(sales), "factura")
    details = type_source(
        flatten_child(sales, "detalle_factura", "detalle"), "detalle_factura"
    )
    payments = type_source(
        flatten_child(sales, "pago_factura", "pagos"), "pago_factura"
    )
    assert invoices.count() == 1
    assert details.count() == payments.count() == 2
    assert sum(row.valor for row in payments.collect()) == Decimal("10.00")
    assert {
        (row.cod_tienda, row.prefijo, row.numero) for row in payments.collect()
    } == {("00001", "FV02", 1)}
