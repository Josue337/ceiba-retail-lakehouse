"""Test Silver publication validation using synthetic families."""

import pytest

pytest.importorskip("pyspark")

from pyspark.sql import SparkSession  # noqa: E402

from pipelines.silver.publication import (  # noqa: E402
    validate_family_candidates,
)


@pytest.fixture(scope="module")
def spark():
    session = (
        SparkSession.builder.master("local[2]")
        .appName("ceiba-silver-publication")
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.sql.ansi.enabled", "true")
        .config("spark.sql.shuffle.partitions", "2")
        .getOrCreate()
    )

    session.sparkContext.setLogLevel("ERROR")

    yield session

    session.stop()


def make_table(spark, table, batch="01"):
    import json

    from pyspark.sql import functions as F

    from pipelines.bronze.historical import CONTRACTS
    from pipelines.bronze.incremental_distributed import read_jsonl_bytes
    from pipelines.bronze.incremental_transform import transform_table
    from pipelines.bronze.lote_02 import (
        SALES_SCHEMA,
        camel,
        flatten_child,
        flatten_invoice,
    )

    invoice = {camel(field["name"]): None for field in CONTRACTS["factura"]["fields"]}

    invoice.update(
        {
            "codTienda": "TEST01",
            "prefijo": "FV",
            "numero": "1",
            "fechaHora": "2026-08-01T12:00:00Z",
            "numCaja": "1",
            "codCanal": "001",
            "subtotal": "100000.25",
            "descuento": "0.00",
            "iva": "0.00",
            "total": "100000.25",
            "estado": "E",
            "updatedAt": "2026-08-01T12:00:00Z",
            "detalle": [
                {
                    "linea": "1",
                    "sku": "SKU001",
                    "cantidad": "1.000",
                    "precioUnitario": "100000.25",
                    "descuentoLinea": None,
                    "ivaLinea": "0.00",
                    "totalLinea": "100000.25",
                }
            ],
            "pagos": [
                {
                    "secuencia": "1",
                    "codMedioPago": "001",
                    "valor": "100000.25",
                    "franquicia": None,
                    "cuotas": None,
                    "numAutorizacion": None,
                }
            ],
        }
    )

    content = (json.dumps(invoice) + "\\n").encode("utf-8")
    raw = read_jsonl_bytes(spark, content, SALES_SCHEMA)

    if table == "factura":
        flattened = flatten_invoice(raw)
    else:
        field = {
            "detalle_factura": "detalle",
            "pago_factura": "pagos",
        }[table]

        flattened = flatten_child(raw, table, field)

    result = transform_table(
        flattened,
        table,
        "02",
        "2026-12-02T03:00:00+00:00",
    )

    return result.withColumn("_lote", F.lit(batch))


@pytest.fixture
def silver(spark):
    tables = {
        table: make_table(spark, table)
        for table in (
            "factura",
            "detalle_factura",
            "pago_factura",
        )
    }

    reconciliation = spark.createDataFrame(
        [
            (
                "TEST01",
                "FV",
                1,
                "01",
                False,
                False,
                0,
                0,
            )
        ],
        """
        cod_tienda string,
        prefijo string,
        numero long,
        _lote string,
        missing_details boolean,
        missing_payments boolean,
        detail_difference long,
        payment_difference long
        """,
    )

    return {
        "family_selection": {
            "candidate_tables": tables,
            "accepted_reconciliation": reconciliation,
            "pending_reconciliation": reconciliation.limit(0),
        }
    }


def test_valid_families(silver):
    result = validate_family_candidates(silver)

    assert result["family_validation_passed"] is True

    assert result["row_counts"] == {
        "factura": 1,
        "detalle_factura": 1,
        "pago_factura": 1,
    }

    assert result["family_publication_ready"] is False
    assert result["publication_ready"] is False


def test_pending_families(silver):
    selection = silver["family_selection"]

    selection["pending_reconciliation"] = selection["accepted_reconciliation"]

    with pytest.raises(
        ValueError,
        match="Unresolved invoice families",
    ):
        validate_family_candidates(silver)


def test_duplicate_invoice(silver):
    tables = silver["family_selection"]["candidate_tables"]

    tables["factura"] = tables["factura"].union(tables["factura"])

    with pytest.raises(
        ValueError,
        match="Duplicate business key",
    ):
        validate_family_candidates(silver)


def test_missing_payment(silver):
    tables = silver["family_selection"]["candidate_tables"]

    tables["pago_factura"] = tables["pago_factura"].limit(0)

    with pytest.raises(
        ValueError,
        match="Missing invoice children",
    ):
        validate_family_candidates(silver)


def test_cross_batch_children(silver, spark):
    tables = silver["family_selection"]["candidate_tables"]

    tables["detalle_factura"] = make_table(
        spark,
        "detalle_factura",
        "02",
    )

    with pytest.raises(
        ValueError,
        match="Orphan or cross-batch records",
    ):
        validate_family_candidates(silver)


def test_missing_reconciliation(silver):
    selection = silver["family_selection"]

    selection["accepted_reconciliation"] = selection["accepted_reconciliation"].limit(0)

    with pytest.raises(
        ValueError,
        match="Missing accepted reconciliation",
    ):
        validate_family_candidates(silver)


def test_invalid_reconciliation(silver):
    from pyspark.sql import functions as F

    selection = silver["family_selection"]

    selection["accepted_reconciliation"] = selection[
        "accepted_reconciliation"
    ].withColumn(
        "payment_difference",
        F.lit(100),
    )

    with pytest.raises(
        ValueError,
        match="Invalid accepted reconciliation",
    ):
        validate_family_candidates(silver)


def test_unauthorized_batch(silver, spark):
    tables = silver["family_selection"]["candidate_tables"]

    tables["factura"] = make_table(
        spark,
        "factura",
        "03",
    )

    with pytest.raises(
        ValueError,
        match="Unauthorized source batch",
    ):
        validate_family_candidates(silver)


@pytest.mark.parametrize(
    ("table", "column"),
    [
        ("detalle_factura", "total_linea"),
        ("pago_factura", "valor"),
    ],
)
def test_independent_reconciliation_rejects_one_cent(
    silver,
    table,
    column,
):
    from decimal import Decimal

    from pyspark.sql import functions as F

    tables = silver["family_selection"]["candidate_tables"]

    frame = tables[table]

    original_type = frame.schema[column].dataType

    tables[table] = frame.withColumn(
        column,
        (F.col(column) + F.lit(Decimal("0.01"))).cast(original_type),
    )

    with pytest.raises(
        ValueError,
        match="Independent monetary reconciliation failed",
    ):
        validate_family_candidates(silver)
