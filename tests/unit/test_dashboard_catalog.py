import json
from unittest.mock import MagicMock, patch

import pytest

from backend.handler import lambda_handler
from backend.sales import get_dashboard_filters


def catalog():
    return {
        "cities": ["Bogota", "Medellin"],
        "stores": [
            {
                "id": "TEST01",
                "name": "Tienda prueba",
                "city": "Bogota",
            },
            {
                "id": "TEST02",
                "name": "Tienda Medellin",
                "city": "Medellin",
            },
        ],
    }


def execute_query(row):
    connection = MagicMock()

    cursor = connection.__enter__.return_value.cursor.return_value
    cursor = cursor.__enter__.return_value
    cursor.fetchone.return_value = row

    with patch(
        "backend.sales.connect_database",
        return_value=connection,
    ):
        result = get_dashboard_filters()

    return result, cursor


def test_valid_catalog():
    payload = catalog()

    result, _ = execute_query((payload,))

    assert result == payload


def test_query_without_parameters():
    _, cursor = execute_query((catalog(),))

    cursor.execute.assert_called_once_with("SELECT dw.dashboard_filters()")


def test_empty_catalog():
    payload = {
        "cities": [],
        "stores": [],
    }

    result, _ = execute_query((payload,))

    assert result == payload


def test_store_without_city():
    payload = catalog()
    payload["stores"][0]["city"] = None

    result, _ = execute_query((payload,))

    assert result["stores"][0]["city"] is None


def test_additional_fields_are_not_exposed():
    payload = catalog()

    payload["internal"] = "private"
    payload["stores"][0]["internal"] = "private"

    result, _ = execute_query((payload,))

    assert "internal" not in result
    assert "internal" not in result["stores"][0]


@pytest.mark.parametrize(
    "row",
    [None, (None,), ("invalid",), ([],)],
)
def test_invalid_database_response(row):
    with pytest.raises(RuntimeError):
        execute_query(row)


@pytest.mark.parametrize(
    "cities",
    [None, {}, "Bogota", [123], [""]],
)
def test_invalid_cities(cities):
    payload = catalog()
    payload["cities"] = cities

    with pytest.raises(RuntimeError):
        execute_query((payload,))


@pytest.mark.parametrize(
    "stores",
    [None, {}, "TEST01", [123]],
)
def test_invalid_stores(stores):
    payload = catalog()
    payload["stores"] = stores

    with pytest.raises(RuntimeError):
        execute_query((payload,))


@pytest.mark.parametrize(
    "field",
    ["id", "name", "city"],
)
def test_missing_store_field(field):
    payload = catalog()

    del payload["stores"][0][field]

    with pytest.raises(RuntimeError):
        execute_query((payload,))


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("id", ""),
        ("id", 123),
        ("name", ""),
        ("name", None),
        ("city", 123),
    ],
)
def test_invalid_store_field(field, value):
    payload = catalog()
    payload["stores"][0][field] = value

    with pytest.raises(RuntimeError):
        execute_query((payload,))


def test_database_connection_error():
    with (
        patch(
            "backend.sales.connect_database",
            side_effect=ConnectionError("Unavailable"),
        ),
        pytest.raises(ConnectionError),
    ):
        get_dashboard_filters()


def catalog_event(parameters=None):
    return {
        "httpMethod": "GET",
        "path": "/sales/filters",
        "queryStringParameters": parameters,
    }


def test_http_success():
    payload = catalog()

    with patch(
        "backend.handler.get_dashboard_filters",
        return_value=payload,
    ) as service:
        response = lambda_handler(
            catalog_event(),
            None,
        )

    assert response["statusCode"] == 200
    assert json.loads(response["body"]) == payload

    service.assert_called_once_with()


def test_http_rejects_parameters():
    with patch("backend.handler.get_dashboard_filters") as service:
        response = lambda_handler(
            catalog_event({"city": "Bogota"}),
            None,
        )

    assert response["statusCode"] == 400

    service.assert_not_called()


def test_http_unavailable():
    with patch(
        "backend.handler.get_dashboard_filters",
        side_effect=ConnectionError("Unavailable"),
    ):
        response = lambda_handler(
            catalog_event(),
            None,
        )

    assert response["statusCode"] == 503

    assert json.loads(response["body"]) == {
        "error": "Dashboard catalog unavailable",
    }
