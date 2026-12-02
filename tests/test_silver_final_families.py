"""Validate conservative invoice family selection."""

import pytest

pytest.importorskip("pyspark")

from pyspark.sql import SparkSession  # noqa: E402

from pipelines.silver.final_families import (  # noqa: E402
    select_family_candidates,
)


def test_family_selection():
    spark = (
        SparkSession.builder.master("local[2]")
        .appName("ceiba-family-selection")
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.sql.ansi.enabled", "true")
        .config("spark.sql.shuffle.partitions", "2")
        .getOrCreate()
    )

    spark.sparkContext.setLogLevel("ERROR")

    try:
        keys = "cod_tienda string, prefijo string, numero long, _lote string"

        invoices = spark.createDataFrame(
            [
                ("T01", "FV", 1, "historical"),
                ("T01", "FV", 2, "02"),
                ("T01", "FV", 3, "01"),
                ("T01", "FV", 4, "01"),
                ("T01", "FV", 5, "02"),
                ("T01", "FV", 6, "02"),
            ],
            keys,
        )

        details = spark.createDataFrame(
            [
                ("T01", "FV", 1, "historical", 1),
                ("T01", "FV", 2, "01", 1),
                ("T01", "FV", 2, "02", 1),
                ("T01", "FV", 2, "02", 2),
                ("T01", "FV", 3, "01", 1),
                ("T01", "FV", 4, "01", 1),
                ("T01", "FV", 6, "02", 1),
            ],
            keys + ", linea int",
        )

        payments = spark.createDataFrame(
            [
                ("T01", "FV", 1, "historical", 1),
                ("T01", "FV", 2, "01", 1),
                ("T01", "FV", 2, "02", 1),
                ("T01", "FV", 3, "01", 1),
                ("T01", "FV", 5, "02", 1),
                ("T01", "FV", 6, "02", 1),
            ],
            keys + ", secuencia int",
        )

        reconciliation = spark.createDataFrame(
            [
                ("T01", "FV", 1, "historical", False, False, 0, 0),
                ("T01", "FV", 2, "01", False, False, 0, 0),
                ("T01", "FV", 2, "02", False, False, 0, 0),
                ("T01", "FV", 3, "01", False, False, 100, 0),
                ("T01", "FV", 4, "01", False, True, 0, None),
                ("T01", "FV", 5, "02", True, False, None, 0),
            ],
            keys
            + ", missing_details boolean"
            + ", missing_payments boolean"
            + ", detail_difference long"
            + ", payment_difference long",
        )

        consolidated = {
            "invoice_candidates": {"clean": invoices},
            "detail_candidates": {"candidates": details},
            "payment_candidates": {"candidates": payments},
            "reconciliation_by_batch": reconciliation,
        }

        result = select_family_candidates(consolidated)

        accepted = result["candidate_tables"]
        pending = result["pending_families"]

        assert {row.numero for row in accepted["factura"].collect()} == {1, 2}

        print("Reconciled families: OK")

        assert {row.numero for row in pending["factura"].collect()} == {3, 4, 5, 6}

        print("Inconsistent families retained: OK")

        assert accepted["detalle_factura"].count() == 3
        assert accepted["pago_factura"].count() == 2

        for table in accepted.values():
            assert table.filter("numero = 2 AND _lote != '02'").count() == 0

        print("Cross-batch mixing prevented: OK")

        assert result["accepted_reconciliation"].count() == 2
        assert result["pending_reconciliation"].count() == 4

        assert result["family_publication_ready"] is False

        print("Publication remains blocked: OK")

    finally:
        spark.stop()
