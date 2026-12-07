import json
from datetime import date
from decimal import Decimal
from unittest.mock import MagicMock

import pytest

from backend.handler import lambda_handler


def request(path, params=None):
    return {
        "httpMethod": "GET",
        "path": path,
        "queryStringParameters": params,
    }


def test_health_endpoint():
    response = lambda_handler(request("/health"), None)
    body = json.loads(response["body"])

    assert response["statusCode"] == 200
    assert body["status"] == "ok"
    assert body["service"] == "ceiba-retail-api"
    assert body["version"] == "0.1.0"


def test_unknown_endpoint():
    response = lambda_handler(request("/unknown"), None)

    assert response["statusCode"] == 404


def test_sales_summary_endpoint(monkeypatch):
    connection = MagicMock()

    cursor = (
        connection.__enter__.return_value.cursor.return_value.__enter__.return_value
    )

    cursor.fetchone.return_value = (
        Decimal("1500000.00"),
        50,
        Decimal("30000.00"),
        42,
    )

    monkeypatch.setattr(
        "backend.sales.connect_database",
        lambda: connection,
    )

    response = lambda_handler(
        request(
            "/sales/summary",
            {
                "startDate": "2026-07-01",
                "endDate": "2026-07-31",
                "city": "Bogota",
                "storeId": "BOG001",
            },
        ),
        None,
    )

    body = json.loads(response["body"])

    assert response["statusCode"] == 200
    assert body["totalSales"] == 1500000
    assert body["invoiceCount"] == 50
    assert body["averageTicket"] == 30000
    assert body["customerCount"] == 42

    assert cursor.execute.call_args.args[1] == (
        date(2026, 7, 1),
        date(2026, 7, 31),
        "Bogota",
        "BOG001",
    )


def test_invalid_date_range():
    response = lambda_handler(
        request(
            "/sales/summary",
            {
                "startDate": "2026-08-01",
                "endDate": "2026-07-01",
            },
        ),
        None,
    )

    assert response["statusCode"] == 400


def test_invalid_date():
    response = lambda_handler(
        request(
            "/sales/summary",
            {"startDate": "invalid"},
        ),
        None,
    )

    assert response["statusCode"] == 400


def test_unknown_filter():
    response = lambda_handler(
        request(
            "/sales/summary",
            {"unknown": "value"},
        ),
        None,
    )

    assert response["statusCode"] == 400


def test_database_unavailable(monkeypatch):
    def unavailable():
        raise RuntimeError("Database unavailable")

    monkeypatch.setattr(
        "backend.sales.connect_database",
        unavailable,
    )

    response = lambda_handler(
        request("/sales/summary"),
        None,
    )

    assert response["statusCode"] == 503
    assert json.loads(response["body"]) == {
        "error": "Sales data unavailable",
    }


@pytest.mark.parametrize(
    "path", ["/sales/summary", "/sales/filters", "/lakehouse/status"]
)
def test_gateway_repeated_filter_rejected_before_database(monkeypatch, path):
    connect = MagicMock()
    monkeypatch.setattr("backend.sales.connect_database", connect)
    event = request(path, {"city": "Cali"})
    event["multiValueQueryStringParameters"] = {"city": ["Cali", "Cali"]}

    response = lambda_handler(event, None)

    assert response["statusCode"] == 400
    assert json.loads(response["body"]) == {"error": "Duplicate query parameters"}
    connect.assert_not_called()


def test_gateway_multivalue_filter_is_bound_as_data(monkeypatch):
    connection = MagicMock()
    cursor = (
        connection.__enter__.return_value.cursor.return_value.__enter__.return_value
    )
    cursor.fetchone.return_value = (Decimal("0"), 0, Decimal("0"), 0)
    monkeypatch.setattr("backend.sales.connect_database", lambda: connection)
    city = "O'Connor"
    event = request("/sales/summary")
    event["multiValueQueryStringParameters"] = {"city": [city]}

    response = lambda_handler(event, None)

    assert response["statusCode"] == 200
    assert json.loads(response["body"]) == {
        "totalSales": 0,
        "invoiceCount": 0,
        "averageTicket": 0,
        "customerCount": 0,
    }
    query, arguments = cursor.execute.call_args.args
    assert city not in query
    assert arguments == (None, None, city, None)


def test_nonfinite_sql_amount_returns_safe_json_error(monkeypatch, caplog):
    connection = MagicMock()
    cursor = (
        connection.__enter__.return_value.cursor.return_value.__enter__.return_value
    )
    cursor.fetchone.return_value = (Decimal("NaN"), 1, Decimal("0"), 0)
    monkeypatch.setattr("backend.sales.connect_database", lambda: connection)

    response = lambda_handler(request("/sales/summary"), None)

    assert response["statusCode"] == 503
    assert json.loads(response["body"]) == {"error": "Sales data unavailable"}
    assert "NaN" not in caplog.text
