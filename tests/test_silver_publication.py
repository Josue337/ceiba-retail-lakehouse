"""Test Silver publication validation using synthetic families."""

import pytest

pytest.importorskip("pyspark")

from pyspark.sql import SparkSession  # noqa: E402

from pipelines.silver.contracts import business_key  # noqa: E402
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
    keys = list(business_key(table))

    values = {
        "cod_tienda": "TEST01",
        "prefijo": "FV",
        "numero": 1,
    }

    row = tuple(values.get(key, 1) for key in keys)

    return spark.createDataFrame(
        [(*row, batch)],
        [*keys, "_lote"],
    )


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
