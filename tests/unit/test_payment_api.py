from copy import deepcopy
from datetime import date
from unittest.mock import MagicMock, patch

import pytest

from backend.sales import get_payment_analytics

FILTERS = (
    date(2026, 7, 1),
    date(2026, 7, 31),
    None,
    None,
)


def payment_response():
    return {
        "summary": {
            "totalAmount": 50000,
            "paymentCount": 1,
            "methodCount": 1,
            "invoiceCount": 1,
            "averagePayment": 50000,
            "mixedInvoiceCount": 0,
            "mainMethod": {
                "code": "001",
                "name": "Efectivo",
                "amount": 50000,
            },
        },
        "methods": [
            {
                "code": "001",
                "name": "Efectivo",
                "type": "Efectivo",
                "amount": 50000,
                "paymentCount": 1,
                "invoiceCount": 1,
                "averagePayment": 50000,
                "share": 100,
            }
        ],
        "monthly": [
            {
                "month": "2026-07",
                "code": "001",
                "name": "Efectivo",
                "amount": 50000,
                "paymentCount": 1,
            }
        ],
        "reconciliation": {
            "invoiceCount": 1,
            "invoiceAmount": 50000,
            "paymentAmount": 50000,
            "difference": 0,
            "missingPaymentCount": 0,
            "mismatchedInvoiceCount": 0,
        },
    }


def execute_query(row, filters=FILTERS):
    connection = MagicMock()
    cursor = connection.__enter__.return_value.cursor.return_value
    cursor = cursor.__enter__.return_value
    cursor.fetchone.return_value = row

    with patch(
        "backend.sales.connect_database",
        return_value=connection,
    ):
        result = get_payment_analytics(filters)

    return result, cursor


def test_payment_summary():
    result, _ = execute_query((payment_response(),))

    assert result["summary"]["totalAmount"] == 50000
    assert result["summary"]["paymentCount"] == 1
    assert result["summary"]["methodCount"] == 1
    assert result["summary"]["mainMethod"]["name"] == "Efectivo"


def test_payment_methods():
    result, _ = execute_query((payment_response(),))

    method = result["methods"][0]

    assert method["code"] == "001"
    assert method["share"] == 100
    assert method["amount"] == 50000


def test_monthly_payments():
    result, _ = execute_query((payment_response(),))

    assert result["monthly"][0]["month"] == "2026-07"
    assert result["monthly"][0]["amount"] == 50000


def test_reconciliation_success():
    result, _ = execute_query((payment_response(),))

    reconciliation = result["reconciliation"]

    assert reconciliation["difference"] == 0
    assert reconciliation["missingPaymentCount"] == 0
    assert reconciliation["mismatchedInvoiceCount"] == 0


def test_mixed_payments():
    payload = payment_response()

    payload["summary"].update(
        paymentCount=2,
        methodCount=2,
        mixedInvoiceCount=1,
        averagePayment=25000,
        mainMethod={
            "code": "002",
            "name": "Tarjeta",
            "amount": 30000,
        },
    )

    payload["methods"][0].update(
        amount=20000,
        averagePayment=20000,
        share=40,
    )

    payload["methods"].append(
        {
            "code": "002",
            "name": "Tarjeta",
            "type": "Tarjeta",
            "amount": 30000,
            "paymentCount": 1,
            "invoiceCount": 1,
            "averagePayment": 30000,
            "share": 60,
        }
    )

    payload["monthly"][0]["amount"] = 20000
    payload["monthly"].append(
        {
            "month": "2026-07",
            "code": "002",
            "name": "Tarjeta",
            "amount": 30000,
            "paymentCount": 1,
        }
    )

    result, _ = execute_query((payload,))

    assert result == payload
    assert result["summary"]["mixedInvoiceCount"] == 1
    assert result["summary"]["invoiceCount"] == 1
    assert result["summary"]["paymentCount"] == 2

    assert (
        sum(method["amount"] for method in result["methods"])
        == result["summary"]["totalAmount"]
    )


def test_reconciliation_difference():
    payload = payment_response()

    payload["reconciliation"].update(
        invoiceAmount=55000,
        difference=-5000,
        mismatchedInvoiceCount=1,
    )

    result, _ = execute_query((payload,))

    assert result["reconciliation"]["difference"] == -5000
    assert result["reconciliation"]["mismatchedInvoiceCount"] == 1


def test_compensated_differences():
    payload = payment_response()

    payload["summary"]["invoiceCount"] = 2
    payload["summary"]["paymentCount"] = 2
    payload["summary"]["averagePayment"] = 25000

    payload["methods"][0].update(
        invoiceCount=2,
        paymentCount=2,
        averagePayment=25000,
    )

    payload["monthly"][0]["paymentCount"] = 2

    payload["reconciliation"].update(
        invoiceCount=2,
        difference=0,
        mismatchedInvoiceCount=2,
    )

    result, _ = execute_query((payload,))

    assert result["reconciliation"]["difference"] == 0
    assert result["reconciliation"]["mismatchedInvoiceCount"] == 2


def test_empty_payments():
    payload = {
        "summary": {
            "totalAmount": 0,
            "paymentCount": 0,
            "methodCount": 0,
            "invoiceCount": 0,
            "averagePayment": 0,
            "mixedInvoiceCount": 0,
            "mainMethod": None,
        },
        "methods": [],
        "monthly": [],
        "reconciliation": {
            "invoiceCount": 0,
            "invoiceAmount": 0,
            "paymentAmount": 0,
            "difference": 0,
            "missingPaymentCount": 0,
            "mismatchedInvoiceCount": 0,
        },
    }

    result, _ = execute_query((payload,))

    assert result == payload


def test_filters_forwarded():
    filters = (
        date(2026, 7, 1),
        date(2026, 7, 31),
        "Bogota",
        "TEST01",
    )

    _, cursor = execute_query(
        (payment_response(),),
        filters,
    )

    cursor.execute.assert_called_once()

    sql, parameters = cursor.execute.call_args.args

    assert "dw.payment_analytics" in sql
    assert parameters == filters


@pytest.mark.parametrize(
    "row",
    [
        None,
        (None,),
        ("invalid",),
        ([],),
    ],
)
def test_invalid_database_response(row):
    with pytest.raises(RuntimeError):
        execute_query(row)


@pytest.mark.parametrize(
    "key",
    ["summary", "methods", "monthly", "reconciliation"],
)
def test_missing_required_field(key):
    payload = deepcopy(payment_response())
    del payload[key]

    with pytest.raises(RuntimeError):
        execute_query((payload,))


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("summary", []),
        ("reconciliation", []),
        ("methods", {}),
        ("monthly", {}),
    ],
)
def test_invalid_field_type(key, value):
    payload = payment_response()
    payload[key] = value

    with pytest.raises(RuntimeError):
        execute_query((payload,))


def test_connection_error():
    with (
        patch(
            "backend.sales.connect_database",
            side_effect=ConnectionError("Unavailable"),
        ),
        pytest.raises(ConnectionError),
    ):
        get_payment_analytics(FILTERS)
