"""Regression tests for monetary normalization across Bronze and Silver."""

import json
from decimal import Decimal

import pytest

pytest.importorskip("pyspark")

from pyspark.sql import SparkSession  # noqa: E402

from pipelines.bronze.historical import CONTRACTS  # noqa: E402
from pipelines.bronze.incremental_distributed import (  # noqa: E402
    read_jsonl_bytes,
)
from pipelines.bronze.incremental_transform import (  # noqa: E402
    configure_spark,
    transform_table,
)
from pipelines.bronze.lote_02 import (  # noqa: E402
    SALES_SCHEMA,
    camel,
    flatten_invoice,
)
from pipelines.silver.deduplication import deduplicate  # noqa: E402
from pipelines.silver.invoice_family import (  # noqa: E402
    ambiguous_parent_batches,
    business_payload,
)

STAMP = "2026-12-02T03:00:00+00:00"


@pytest.fixture(scope="module")
def spark():
    session = (
        SparkSession.builder.master("local[2]")
        .appName("monetary-normalization-regression")
        .config("spark.ui.enabled", "false")
        .config("spark.sql.shuffle.partitions", "2")
        .getOrCreate()
    )
    session.sparkContext.setLogLevel("ERROR")
    configure_spark(session)
    yield session
    session.stop()


def invoice(amount):
    row = {camel(field["name"]): None for field in CONTRACTS["factura"]["fields"]}

    row.update(
        {
            "codTienda": "TEST01",
            "prefijo": "FV02",
            "numero": "100",
            "fechaHora": "2026-08-01T12:00:00Z",
            "numCaja": "1",
            "codCanal": "001",
            "subtotal": amount,
            "descuento": "0.00",
            "iva": "0.00",
            "total": amount,
            "estado": "E",
            "updatedAt": "2026-08-01T12:00:00Z",
            "detalle": [],
            "pagos": [],
        }
    )
    return row


def bronze_invoices(spark, records):
    content = "".join(json.dumps(record) + "\n" for record in records).encode("utf-8")

    raw = read_jsonl_bytes(spark, content, SALES_SCHEMA)

    return transform_table(
        flatten_invoice(raw),
        "factura",
        "02",
        STAMP,
    )


@pytest.mark.parametrize(
    ("number", "text"),
    [
        (125000, "125000.00"),
        (289500.25, "289500.2500"),
        (95000.5, "95000.50"),
        (64999.99, "64999.99"),
    ],
)
def test_equivalent_monetary_representations(spark, number, text):
    first = invoice(number)
    second = invoice(text)

    first["descuento"] = 0
    first["iva"] = 0

    bronze = bronze_invoices(spark, [first, second])

    assert bronze.count() == 2

    assert bronze.select("total").distinct().first()[0] == Decimal(text)

    assert bronze.select("_hash_registro").distinct().count() == 1

    payloads = bronze.select(business_payload("factura").alias("payload"))

    assert payloads.distinct().count() == 1

    result = deduplicate(bronze, "factura")

    assert result["clean"].count() == 1
    assert result["duplicates"].count() == 1
    assert result["conflicts"].count() == 0
    assert result["superseded"].count() == 0

    assert ambiguous_parent_batches(bronze).count() == 0


def test_real_one_cent_conflict(spark):
    bronze = bronze_invoices(
        spark,
        [invoice("100.00"), invoice("100.01")],
    )

    result = deduplicate(bronze, "factura")

    assert result["clean"].count() == 0
    assert result["duplicates"].count() == 0
    assert result["conflicts"].count() == 2

    assert ambiguous_parent_batches(bronze).count() == 1


@pytest.mark.parametrize("amount", ["100.001", "invalid", None])
def test_invalid_monetary_values_rejected(spark, amount):
    with pytest.raises(ValueError, match="conversion errors"):
        bronze_invoices(spark, [invoice(amount)])


def test_equivalent_complete_invoice_family(spark):
    from copy import deepcopy

    from pipelines.bronze.lote_02 import flatten_child
    from pipelines.silver.child_deduplication import (
        deduplicate_children_by_batch,
    )
    from pipelines.silver.final_families import (
        select_family_candidates,
    )
    from pipelines.silver.invoice_family import (
        analyze_invoice_families,
    )
    from pipelines.silver.reconciliation import (
        reconcile_invoice_batches,
    )

    first = invoice(100000.25)

    first["detalle"] = [
        {
            "linea": "1",
            "sku": "SKU001",
            "cantidad": "1.000",
            "precioUnitario": "60000.25",
            "descuentoLinea": None,
            "ivaLinea": "0.00",
            "totalLinea": "60000.25",
        },
        {
            "linea": "2",
            "sku": "SKU002",
            "cantidad": "1.000",
            "precioUnitario": "40000.00",
            "descuentoLinea": None,
            "ivaLinea": "0.00",
            "totalLinea": "40000.00",
        },
    ]

    first["pagos"] = [
        {
            "secuencia": "1",
            "codMedioPago": "001",
            "valor": "30000.00",
            "franquicia": None,
            "cuotas": None,
            "numAutorizacion": None,
        },
        {
            "secuencia": "2",
            "codMedioPago": "002",
            "valor": "70000.25",
            "franquicia": None,
            "cuotas": None,
            "numAutorizacion": None,
        },
    ]

    second = deepcopy(first)

    second["subtotal"] = "100000.2500"
    second["total"] = "100000.25"
    second["descuento"] = 0
    second["iva"] = 0

    second["detalle"][0]["precioUnitario"] = 60000.25
    second["detalle"][0]["totalLinea"] = 60000.25
    second["pagos"][1]["valor"] = 70000.25

    content = "".join(json.dumps(row) + "\n" for row in [first, second]).encode("utf-8")

    raw = read_jsonl_bytes(spark, content, SALES_SCHEMA)

    invoices = transform_table(
        flatten_invoice(raw),
        "factura",
        "02",
        STAMP,
    ).cache()

    details = transform_table(
        flatten_child(raw, "detalle_factura", "detalle"),
        "detalle_factura",
        "02",
        STAMP,
    ).cache()

    payments = transform_table(
        flatten_child(raw, "pago_factura", "pagos"),
        "pago_factura",
        "02",
        STAMP,
    ).cache()

    assert invoices.count() == 2
    assert details.count() == 4
    assert payments.count() == 4

    diagnostics = analyze_invoice_families(invoices, details, payments)

    assert diagnostics["invoice_candidates"].count() == 1
    assert diagnostics["invoice_duplicates"].count() == 1

    for name in (
        "invoice_conflicts",
        "ambiguous_parent_batches",
        "detail_conflict_keys",
        "payment_conflict_keys",
        "orphan_details",
        "orphan_payments",
    ):
        assert diagnostics[name].count() == 0, name

    parents = deduplicate(invoices, "factura")

    children = deduplicate_children_by_batch(details, "detalle_factura")

    payment_result = deduplicate_children_by_batch(payments, "pago_factura")

    assert children["candidates"].count() == 2
    assert children["duplicates"].count() == 2
    assert children["conflicts"].count() == 0

    assert payment_result["candidates"].count() == 2
    assert payment_result["duplicates"].count() == 2
    assert payment_result["conflicts"].count() == 0

    reconciliation = reconcile_invoice_batches(
        parents["clean"],
        children["candidates"],
        payment_result["candidates"],
    )

    result = reconciliation.first()

    assert result.invoice_total == Decimal("100000.25")
    assert result.detail_total == Decimal("100000.25")
    assert result.payment_total == Decimal("100000.25")

    assert result.detail_difference == Decimal("0.00")
    assert result.payment_difference == Decimal("0.00")

    assert not result.missing_details
    assert not result.missing_payments

    selected = select_family_candidates(
        {
            "invoice_candidates": parents,
            "detail_candidates": children,
            "payment_candidates": payment_result,
            "reconciliation_by_batch": reconciliation,
        }
    )

    assert selected["pending_reconciliation"].count() == 0
    assert selected["accepted_reconciliation"].count() == 1

    assert {
        name: frame.count() for name, frame in selected["candidate_tables"].items()
    } == {
        "factura": 1,
        "detalle_factura": 2,
        "pago_factura": 2,
    }

    assert selected["family_publication_ready"] is False

    invoices.unpersist()
    details.unpersist()
    payments.unpersist()
