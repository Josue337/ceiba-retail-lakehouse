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


@pytest.fixture
def cursor(monkeypatch):
    connection = MagicMock()

    cursor = (
        connection.__enter__.return_value.cursor.return_value.__enter__.return_value
    )

    monkeypatch.setattr(
        "backend.sales.connect_database",
        lambda: connection,
    )

    return cursor


def test_temporal_endpoint(cursor):
    amount = Decimal("50000.00")

    cursor.fetchall.return_value = [
        ("daily", "2026-07-01", None, None, amount, 1),
        ("monthly", "2026-07", None, None, amount, 1),
        ("hourly", None, None, 10, amount, 1),
        ("heatmap", None, 3, 10, amount, 1),
    ]

    response = lambda_handler(
        request(
            "/sales/temporal",
            {
                "startDate": "2026-07-01",
                "endDate": "2026-07-31",
                "city": "Bogota",
                "storeId": "TEST01",
            },
        ),
        None,
    )

    assert response["statusCode"] == 200

    assert json.loads(response["body"]) == {
        "daily": [
            {
                "date": "2026-07-01",
                "sales": 50000,
                "invoiceCount": 1,
            }
        ],
        "monthly": [
            {
                "month": "2026-07",
                "sales": 50000,
                "invoiceCount": 1,
            }
        ],
        "hourly": [
            {
                "hour": 10,
                "sales": 50000,
                "invoiceCount": 1,
            }
        ],
        "heatmap": [
            {
                "weekday": 3,
                "hour": 10,
                "sales": 50000,
                "invoiceCount": 1,
            }
        ],
    }

    assert "dw.sales_temporal(" in (cursor.execute.call_args.args[0])

    assert cursor.execute.call_args.args[1] == (
        date(2026, 7, 1),
        date(2026, 7, 31),
        "Bogota",
        "TEST01",
    )


def test_geography_endpoint(cursor):
    cursor.fetchall.return_value = [
        (
            "TEST01",
            "Tienda prueba",
            "11001",
            "Bogota",
            "Bogota",
            "Centro",
            "Supermercado",
            Decimal("4.600000"),
            Decimal("-74.080000"),
            Decimal("500.00"),
            Decimal("50000.00"),
            1,
            Decimal("50000.00"),
            Decimal("100.00"),
        )
    ]

    response = lambda_handler(
        request(
            "/sales/geography",
            {"city": "Bogota", "storeId": "TEST01"},
        ),
        None,
    )

    assert response["statusCode"] == 200

    assert json.loads(response["body"]) == {
        "stores": [
            {
                "storeId": "TEST01",
                "storeName": "Tienda prueba",
                "municipalityCode": "11001",
                "city": "Bogota",
                "department": "Bogota",
                "region": "Centro",
                "storeFormat": "Supermercado",
                "latitude": 4.6,
                "longitude": -74.08,
                "areaM2": 500,
                "sales": 50000,
                "invoiceCount": 1,
                "averageTicket": 50000,
                "salesPerM2": 100,
            }
        ]
    }

    assert "dw.sales_geography(" in (cursor.execute.call_args.args[0])

    assert cursor.execute.call_args.args[1] == (
        None,
        None,
        "Bogota",
        "TEST01",
    )


def test_geography_preserves_missing_values(cursor):
    cursor.fetchall.return_value = [
        (
            "TEST02",
            "Tienda sin geografia",
            "11001",
            None,
            None,
            None,
            "Supermercado",
            None,
            None,
            None,
            Decimal("10000.00"),
            2,
            Decimal("5000.00"),
            None,
        )
    ]

    response = lambda_handler(
        request("/sales/geography"),
        None,
    )

    assert response["statusCode"] == 200

    store = json.loads(response["body"])["stores"][0]

    assert store["latitude"] is None
    assert store["longitude"] is None
    assert store["areaM2"] is None
    assert store["salesPerM2"] is None
    assert store["city"] is None
    assert store["department"] is None
    assert store["region"] is None
    assert store["sales"] == 10000
    assert store["invoiceCount"] == 2


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        (
            "/sales/temporal",
            {
                "daily": [],
                "monthly": [],
                "hourly": [],
                "heatmap": [],
            },
        ),
        (
            "/sales/geography",
            {"stores": []},
        ),
    ],
)
def test_empty_analytics(cursor, path, expected):
    cursor.fetchall.return_value = []

    response = lambda_handler(request(path), None)

    assert response["statusCode"] == 200
    assert json.loads(response["body"]) == expected


@pytest.mark.parametrize(
    "path",
    ["/sales/temporal", "/sales/geography"],
)
@pytest.mark.parametrize(
    "params",
    [
        {"startDate": "invalid"},
        {"unknown": "value"},
        {"city": " "},
        {
            "startDate": "2026-08-01",
            "endDate": "2026-07-01",
        },
    ],
)
def test_invalid_analytics_filters(cursor, path, params):
    response = lambda_handler(
        request(path, params),
        None,
    )

    assert response["statusCode"] == 400

    assert json.loads(response["body"]) == {
        "error": "Invalid sales filters",
    }

    cursor.execute.assert_not_called()


@pytest.mark.parametrize(
    "path",
    ["/sales/temporal", "/sales/geography"],
)
def test_analytics_database_unavailable(monkeypatch, path):
    def unavailable():
        raise RuntimeError("Database unavailable")

    monkeypatch.setattr(
        "backend.sales.connect_database",
        unavailable,
    )

    response = lambda_handler(request(path), None)

    assert response["statusCode"] == 503

    assert json.loads(response["body"]) == {
        "error": "Sales data unavailable",
    }


def test_unexpected_temporal_grouping(cursor):
    cursor.fetchall.return_value = [
        (
            "unexpected",
            None,
            None,
            None,
            Decimal("50000.00"),
            1,
        )
    ]

    response = lambda_handler(
        request("/sales/temporal"),
        None,
    )

    assert response["statusCode"] == 503

    assert json.loads(response["body"]) == {
        "error": "Sales data unavailable",
    }
