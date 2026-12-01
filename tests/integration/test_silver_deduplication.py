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
        batch="01",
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
        batch="01",
    )

    late = invoice(
        spark,
        total="55000.00",
        updated="2026-07-12T12:00:00",
        batch="02",
    )

    source = recent.unionByName(late)
    result = deduplicate(source, "factura")

    assert result["clean"].first()._lote == "01"
    assert reconcile(source, result)["superseded"] == 1


def test_equal_timestamp_conflict(spark):
    first = invoice(
        spark,
        total="50000.00",
        batch="02",
    )

    second = invoice(
        spark,
        total="70000.00",
        batch="02",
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
        batch="01",
    )

    source = old.unionByName(new)
    result = deduplicate(source, "factura")

    assert result["clean"].first().estado == "C"
    assert reconcile(source, result)["superseded"] == 1


def test_identical_content_across_batches(spark):
    source = invoice(spark).unionByName(invoice(spark, batch="02"))

    result = deduplicate(source, "factura")

    assert result["clean"].first()._lote == "02"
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


@pytest.mark.parametrize(
    ("column", "data_type"),
    [
        ("cod_tienda", "string"),
        ("prefijo", "string"),
        ("numero", "bigint"),
        ("updated_at", "timestamp"),
        ("total", "decimal(14,2)"),
        ("_lote", "string"),
        ("_fecha_ingesta", "timestamp"),
        ("_hash_registro", "string"),
        ("_origen", "string"),
        ("_fuente", "string"),
    ],
)
def test_required_null_rejected(spark, column, data_type):
    from pyspark.sql import functions as F

    source = invoice(spark).withColumn(
        column,
        F.lit(None).cast(data_type),
    )

    with pytest.raises(ValueError, match=f"null_{column}"):
        deduplicate(source, "factura")


@pytest.mark.parametrize(
    "batch",
    ["03", "lote_01", "lote_02", "unknown", ""],
)
def test_invalid_bronze_batch_rejected(spark, batch):
    source = invoice(spark, batch=batch)

    with pytest.raises(ValueError, match="invalid_batch"):
        deduplicate(source, "factura")


@pytest.mark.parametrize(
    ("column", "value", "error"),
    [
        ("cod_tienda", "   ", "empty_cod_tienda"),
        ("prefijo", "", "empty_prefijo"),
        ("_origen", "", "invalid_origin"),
        ("_fuente", "cliente", "invalid_source"),
        ("_hash_registro", "invalid", "invalid_hash"),
    ],
)
def test_invalid_metadata_and_strings(spark, column, value, error):
    from pyspark.sql import functions as F

    source = invoice(spark).withColumn(
        column,
        F.lit(value),
    )

    with pytest.raises(ValueError, match=error):
        deduplicate(source, "factura")


def test_wrong_monetary_type_rejected(spark):
    from pyspark.sql import functions as F

    source = invoice(spark).withColumn(
        "total",
        F.col("total").cast("double"),
    )

    with pytest.raises(
        ValueError,
        match=r"Unexpected Silver type: factura\.total",
    ):
        deduplicate(source, "factura")


def test_wrong_metadata_type_rejected(spark):
    from pyspark.sql import functions as F

    source = invoice(spark).withColumn(
        "_fecha_ingesta",
        F.col("_fecha_ingesta").cast("string"),
    )

    with pytest.raises(
        ValueError,
        match="Unexpected Silver metadata type",
    ):
        deduplicate(source, "factura")


def test_duplicate_column_rejected(spark):
    source = invoice(spark).select("*", "numero")

    with pytest.raises(
        ValueError,
        match="Unexpected Silver columns",
    ):
        deduplicate(source, "factura")


def test_incremental_nonversioned_table_rejected(spark):
    raw = spark.createDataFrame(
        [("001", "Test", False)],
        "cod_canal string, nombre string, es_digital boolean",
    )

    source = add_metadata(
        raw,
        "canal_venta",
        "2026-12-01T20:00:00+00:00",
        batch="01",
    )

    with pytest.raises(ValueError, match="invalid_batch"):
        deduplicate(source, "canal_venta")


def test_nullable_customer_fields_accepted(spark):
    source = invoice(spark)

    result = deduplicate(source, "factura")
    row = result["clean"].first()

    assert row.cliente_tipo_doc is None
    assert row.cliente_num_doc is None


def test_empty_dataframe(spark):
    source = invoice(spark).limit(0)

    result = deduplicate(source, "factura")

    assert reconcile(source, result) == {
        "clean": 0,
        "conflicts": 0,
        "duplicates": 0,
        "superseded": 0,
    }


def test_all_batch_priorities(spark):
    source = (
        invoice(spark, batch="historical")
        .unionByName(invoice(spark, batch="01"))
        .unionByName(invoice(spark, batch="02"))
    )

    result = deduplicate(source, "factura")

    assert result["clean"].first()._lote == "02"

    assert reconcile(source, result) == {
        "clean": 1,
        "conflicts": 0,
        "duplicates": 2,
        "superseded": 0,
    }


def test_historical_ingestion_normalized(spark):
    from pyspark.sql import functions as F

    from pipelines.silver.validation import normalize_ingestion

    source = invoice(spark).withColumn(
        "_fecha_ingesta",
        F.lit("2026-11-29").cast("date"),
    )

    normalized = normalize_ingestion(source, "factura")

    assert dict(normalized.dtypes)["_fecha_ingesta"] == "timestamp"

    row = normalized.select(
        F.date_format("_fecha_ingesta", "yyyy-MM-dd HH:mm:ss").alias("stamp")
    ).first()

    assert row.stamp == "2026-11-29 00:00:00"


def test_incremental_ingestion_preserved(spark):
    from pipelines.silver.validation import normalize_ingestion

    source = invoice(spark, batch="02")
    normalized = normalize_ingestion(source, "factura")

    assert source.schema == normalized.schema
    assert source.collect() == normalized.collect()


def test_normalization_requires_utc(spark):
    from pipelines.silver.validation import normalize_ingestion

    source = invoice(spark)

    previous = spark.conf.get("spark.sql.session.timeZone")

    try:
        spark.conf.set(
            "spark.sql.session.timeZone",
            "America/Bogota",
        )

        with pytest.raises(ValueError, match="timezone UTC"):
            normalize_ingestion(source, "factura")
    finally:
        spark.conf.set(
            "spark.sql.session.timeZone",
            previous,
        )


def test_mixed_ingestion_types_consolidated(spark):
    from pyspark.sql import functions as F

    from pipelines.silver.validation import normalize_ingestion

    historical = invoice(spark).withColumn(
        "_fecha_ingesta",
        F.lit("2026-11-29").cast("date"),
    )

    july = invoice(spark, batch="01")
    august = invoice(spark, batch="02")

    source = (
        normalize_ingestion(historical, "factura")
        .unionByName(normalize_ingestion(july, "factura"))
        .unionByName(normalize_ingestion(august, "factura"))
    )

    result = deduplicate(source, "factura")

    assert result["clean"].first()._lote == "02"
    assert reconcile(source, result)["duplicates"] == 2
