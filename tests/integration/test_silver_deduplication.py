"""Integration tests for Silver business-key deduplication."""

from datetime import datetime
from decimal import Decimal

import pytest

pytest.importorskip("pyspark")

from pyspark.sql import SparkSession  # noqa: E402

from pipelines.bronze.historical import add_metadata  # noqa: E402
from pipelines.silver.deduplication import deduplicate  # noqa: E402


@pytest.fixture(scope="module")
def spark():
    session = (
        SparkSession.builder.master("local[2]")
        .appName("silver-deduplication-tests")
        .config("spark.ui.enabled", "false")
        .config("spark.sql.shuffle.partitions", "2")
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.sql.ansi.enabled", "true")
        .getOrCreate()
    )
    session.sparkContext.setLogLevel("ERROR")
    yield session
    session.stop()


INVOICE_SCHEMA = """
    cod_tienda string,
    prefijo string,
    numero bigint,
    cufe string,
    fecha_hora timestamp,
    num_caja smallint,
    cod_canal string,
    cliente_tipo_doc string,
    cliente_num_doc string,
    subtotal decimal(14,2),
    descuento decimal(14,2),
    iva decimal(14,2),
    total decimal(14,2),
    estado string,
    updated_at timestamp
"""


def invoice(
    spark,
    *,
    store="TEST01",
    number=100,
    total="50000.00",
    updated="2026-06-10T12:00:00",
    batch="historical",
    status="A",
):
    amount = Decimal(total)

    row = (
        store,
        "FV",
        number,
        None,
        datetime(2026, 6, 1, 12),
        1,
        "001",
        None,
        None,
        amount,
        Decimal("0.00"),
        Decimal("0.00"),
        amount,
        status,
        datetime.fromisoformat(updated),
    )

    df = spark.createDataFrame(
        [row],
        INVOICE_SCHEMA,
    )

    return add_metadata(
        df,
        "factura",
        "2026-12-01T20:00:00+00:00",
        origin="test",
        batch=batch,
    )


def reconcile(source, result):
    counts = {name: df.count() for name, df in result.items()}

    assert source.count() == sum(counts.values())

    return counts


def test_exact_duplicates(spark):
    row = invoice(spark)
    source = row.unionByName(row)

    result = deduplicate(source, "factura")

    assert reconcile(source, result) == {
        "clean": 1,
        "conflicts": 0,
        "duplicates": 1,
        "superseded": 0,
    }


def test_latest_update(spark):
    old = invoice(spark)

    new = invoice(
        spark,
        total="60000.00",
        updated="2026-07-15T12:00:00",
        batch="lote_01",
    )

    source = old.unionByName(new)
    result = deduplicate(source, "factura")

    assert result["clean"].first().total == Decimal("60000.00")
    assert reconcile(source, result)["superseded"] == 1


def test_late_arrival(spark):
    recent = invoice(
        spark,
        total="60000.00",
        updated="2026-07-15T12:00:00",
        batch="lote_01",
    )

    late = invoice(
        spark,
        total="55000.00",
        updated="2026-07-12T12:00:00",
        batch="lote_02",
    )

    source = recent.unionByName(late)
    result = deduplicate(source, "factura")

    assert result["clean"].first()._lote == "lote_01"
    assert reconcile(source, result)["superseded"] == 1


def test_equal_timestamp_conflict(spark):
    first = invoice(
        spark,
        total="50000.00",
        batch="lote_02",
    )

    second = invoice(
        spark,
        total="70000.00",
        batch="lote_02",
    )

    source = first.unionByName(second)
    result = deduplicate(source, "factura")

    assert reconcile(source, result) == {
        "clean": 0,
        "conflicts": 2,
        "duplicates": 0,
        "superseded": 0,
    }


def test_same_number_different_stores(spark):
    source = invoice(
        spark,
        store="TEST01",
    ).unionByName(invoice(spark, store="TEST02"))

    result = deduplicate(source, "factura")

    assert reconcile(source, result)["clean"] == 2


def test_latest_status_preserved(spark):
    old = invoice(spark, status="A")

    new = invoice(
        spark,
        status="C",
        updated="2026-07-15T12:00:00",
        batch="lote_01",
    )

    source = old.unionByName(new)
    result = deduplicate(source, "factura")

    assert result["clean"].first().estado == "C"
    assert reconcile(source, result)["superseded"] == 1


def test_identical_content_across_batches(spark):
    source = invoice(spark).unionByName(invoice(spark, batch="lote_02"))

    result = deduplicate(source, "factura")

    assert result["clean"].first()._lote == "lote_02"
    assert reconcile(source, result)["duplicates"] == 1


def test_nonversioned_duplicates(spark):
    raw = spark.createDataFrame(
        [("001", "Test", False)],
        "cod_canal string, nombre string, es_digital boolean",
    )

    row = add_metadata(
        raw,
        "canal_venta",
        "2026-12-01T20:00:00+00:00",
    )

    source = row.unionByName(row)
    result = deduplicate(source, "canal_venta")

    assert reconcile(source, result)["clean"] == 1


def test_nonversioned_conflicts(spark):
    raw = spark.createDataFrame(
        [
            ("001", "Test A", False),
            ("001", "Test B", True),
        ],
        "cod_canal string, nombre string, es_digital boolean",
    )

    source = add_metadata(
        raw,
        "canal_venta",
        "2026-12-01T20:00:00+00:00",
    )

    result = deduplicate(source, "canal_venta")

    assert reconcile(source, result)["conflicts"] == 2


@pytest.mark.parametrize(
    "table",
    ["detalle_factura", "pago_factura"],
)
def test_children_require_parent_processing(spark, table):
    with pytest.raises(ValueError, match="parent-aware"):
        deduplicate(invoice(spark), table)


def test_missing_column_rejected(spark):
    source = invoice(spark).drop("updated_at")

    with pytest.raises(ValueError, match="Unexpected Silver columns"):
        deduplicate(source, "factura")
