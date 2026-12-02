from unittest.mock import MagicMock, patch

import pytest

from backend.sales import get_product_analytics

FILTERS = (None, None, None, None)


def empty_analytics():
    return {
        "summary": {
            "sales": 0,
            "invoiceCount": 0,
            "productCount": 0,
            "units": 0,
            "unitsPerTicket": 0,
            "privateLabelSales": 0,
            "privateLabelShare": None,
        },
        "categories": [],
        "brands": [],
        "products": [],
        "quantities": [],
        "privateLabels": [],
    }


def execute_analytics(row, filters=FILTERS):
    connection = MagicMock()
    cursor = connection.cursor.return_value.__enter__.return_value
    cursor.fetchone.return_value = row

    with patch("backend.sales.connect_database") as connect:
        connect.return_value.__enter__.return_value = connection
        result = get_product_analytics(filters)

    return result, cursor


def test_product_empty_period():
    expected = empty_analytics()

    result, _ = execute_analytics((expected,))

    assert result == expected
    assert result["summary"]["privateLabelShare"] is None


def test_product_summary():
    expected = empty_analytics()

    expected["summary"] = {
        "sales": 50000,
        "invoiceCount": 1,
        "productCount": 1,
        "units": 2,
        "unitsPerTicket": 2,
        "privateLabelSales": 0,
        "privateLabelShare": 0,
    }

    result, _ = execute_analytics((expected,))

    assert result["summary"] == expected["summary"]


def test_product_fractional_quantities():
    expected = empty_analytics()

    expected["quantities"] = [
        {"unitOfMeasure": "UND", "quantity": 2},
        {"unitOfMeasure": "KG", "quantity": 1.375},
    ]

    result, _ = execute_analytics((expected,))

    assert result["quantities"][0]["quantity"] == 2
    assert result["quantities"][1]["quantity"] == 1.375
    assert result["quantities"][1]["unitOfMeasure"] == "KG"


def test_product_private_label_segments():
    expected = empty_analytics()

    expected["privateLabels"] = [
        {"segment": "private", "sales": 20000, "productCount": 1},
        {"segment": "other", "sales": 25000, "productCount": 1},
        {"segment": "unknown", "sales": 5000, "productCount": 1},
    ]

    result, _ = execute_analytics((expected,))

    assert result["privateLabels"] == expected["privateLabels"]
    assert len(result["privateLabels"]) == 3


def test_product_missing_classification():
    expected = empty_analytics()

    expected["products"] = [
        {
            "sku": "SKU002",
            "productName": "Test product",
            "category": None,
            "brand": None,
            "isPrivateLabel": None,
            "unitOfMeasure": "KG",
            "quantity": 1.375,
            "sales": 10000,
            "invoiceCount": 1,
        }
    ]

    result, _ = execute_analytics((expected,))

    product = result["products"][0]

    assert product["category"] is None
    assert product["brand"] is None
    assert product["isPrivateLabel"] is None
    assert product["quantity"] == 1.375


def test_product_filters_forwarded():
    filters = (
        "2026-07-01",
        "2026-07-31",
        "Bogota",
        "TEST01",
    )

    _, cursor = execute_analytics(
        (empty_analytics(),),
        filters,
    )

    cursor.execute.assert_called_once()

    query, parameters = cursor.execute.call_args.args

    assert "dw.product_analytics" in query
    assert parameters == filters


@pytest.mark.parametrize("row", [None, (None,), ([],), ("invalid",)])
def test_product_invalid_database_response(row):
    with pytest.raises(
        RuntimeError,
        match="Product analytics unavailable",
    ):
        execute_analytics(row)


def test_product_missing_summary():
    payload = empty_analytics()
    del payload["summary"]

    with pytest.raises(
        RuntimeError,
        match="Product summary unavailable",
    ):
        execute_analytics((payload,))


@pytest.mark.parametrize(
    "key",
    [
        "categories",
        "brands",
        "products",
        "quantities",
        "privateLabels",
    ],
)
def test_product_invalid_arrays(key):
    payload = empty_analytics()
    payload[key] = None

    with pytest.raises(
        RuntimeError,
        match="Invalid product analytics response",
    ):
        execute_analytics((payload,))


def test_product_database_unavailable():
    with patch(
        "backend.sales.connect_database",
        side_effect=ConnectionError("Database unavailable"),
    ):
        with pytest.raises(ConnectionError):
            get_product_analytics(FILTERS)
