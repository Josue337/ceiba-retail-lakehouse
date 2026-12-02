"""Test explicit Silver quarantine authorization."""

import pytest

pytest.importorskip("pyspark")

from pyspark.sql import SparkSession  # noqa: E402

from pipelines.silver.quarantine import (  # noqa: E402
    validate_quarantine,
)


@pytest.fixture(scope="module")
def spark():
    session = (
        SparkSession.builder.master("local[2]")
        .appName("ceiba-quarantine")
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.sql.ansi.enabled", "true")
        .config("spark.sql.shuffle.partitions", "2")
        .getOrCreate()
    )

    session.sparkContext.setLogLevel("ERROR")

    yield session

    session.stop()


@pytest.fixture
def case(spark):
    schema = "cod_tienda string, prefijo string, numero long"

    authorized = spark.createDataFrame(
        [("TEST01", "FV", number) for number in range(1, 5)],
        schema,
    )

    issues = spark.createDataFrame(
        [
            (
                "TEST01",
                "FV",
                number,
                "02",
                "INVOICE_CONFLICT",
            )
            for number in range(1, 5)
        ],
        schema + ", _lote string, reason string",
    )

    accepted = spark.createDataFrame(
        [("TEST01", "FV", 10)],
        schema,
    )

    tables = (
        "factura",
        "detalle_factura",
        "pago_factura",
    )

    silver = {
        "family_issues": issues,
        "family_review": {table: authorized for table in tables},
        "family_selection": {"candidate_tables": {table: accepted for table in tables}},
    }

    return silver, authorized


def test_authorized_quarantine(case):
    silver, authorized = case

    result = validate_quarantine(silver, authorized)

    assert result["quarantine_validation_passed"] is True
    assert result["family_count"] == 4

    assert result["row_counts"] == {
        "factura": 4,
        "detalle_factura": 4,
        "pago_factura": 4,
    }


def test_unauthorized_family(case):
    silver, authorized = case

    with pytest.raises(
        ValueError,
        match="Unauthorized invoice family exclusion",
    ):
        validate_quarantine(
            silver,
            authorized.filter("numero != 4"),
        )


def test_unexpected_reason(case):
    from pyspark.sql import functions as F

    silver, authorized = case

    silver["family_issues"] = silver["family_issues"].withColumn(
        "reason",
        F.lit("ORPHAN_PAYMENT"),
    )

    with pytest.raises(
        ValueError,
        match="Unauthorized quarantine reason or batch",
    ):
        validate_quarantine(silver, authorized)


def test_missing_expected_family(case):
    silver, authorized = case

    silver["family_issues"] = silver["family_issues"].filter("numero != 4")

    with pytest.raises(
        ValueError,
        match="Expected quarantine family not found",
    ):
        validate_quarantine(silver, authorized)


def test_quarantined_family_selected(case):
    silver, authorized = case

    silver["family_selection"]["candidate_tables"]["factura"] = authorized

    with pytest.raises(
        ValueError,
        match="Quarantined family remains selected",
    ):
        validate_quarantine(silver, authorized)


def test_missing_quarantine_evidence(case):
    silver, authorized = case

    silver["family_review"]["pago_factura"] = authorized.filter("numero != 4")

    with pytest.raises(
        ValueError,
        match="Missing quarantine evidence",
    ):
        validate_quarantine(silver, authorized)
