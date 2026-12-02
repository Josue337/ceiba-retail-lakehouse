import json
from unittest.mock import MagicMock, patch

import pytest

from backend.handler import lambda_handler
from backend.sales import get_lakehouse_status

TABLES = {
    "dim_fecha": "dimension",
    "dim_hora": "dimension",
    "dim_tienda": "dimension",
    "dim_producto": "dimension",
    "dim_cliente": "dimension",
    "dim_canal": "dimension",
    "dim_medio_pago": "dimension",
    "dim_horario_tienda": "dimension",
    "fact_factura": "fact",
    "fact_ventas": "fact",
    "fact_pagos": "fact",
    "fact_metas": "fact",
}


def monitoring_response():
    publication = {
        "executionId": "85f63db6-8d08-4f93-90c2-8bc3f08279f4",
        "publishedAt": "2026-12-01T15:00:00+00:00",
    }

    return {
        "checkedAt": "2026-12-01T16:00:00+00:00",
        "summary": {
            "dimensionCount": 8,
            "factCount": 4,
            "tableCount": 12,
            "totalRows": 12,
            "dimensionRows": 8,
            "factRows": 4,
            "matchingTables": 12,
            "mismatchedTables": 0,
            "unverifiedTables": 0,
            "publicationCount": 1,
        },
        "inventory": [
            {
                "tableName": name,
                "tableType": table_type,
                "rowCount": 1,
                "publishedRows": 1,
                "difference": 0,
                "matchesPublication": True,
            }
            for name, table_type in TABLES.items()
        ],
        "latestPublication": publication.copy(),
        "publications": [
            {
                **publication,
                "rowCounts": {name: 1 for name in TABLES},
            }
        ],
        "approvedSalesStates": ["A"],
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
        result = get_lakehouse_status()

    return result, cursor


def test_monitoring_summary():
    result, _ = execute_query((monitoring_response(),))

    summary = result["summary"]

    assert summary["dimensionCount"] == 8
    assert summary["factCount"] == 4
    assert summary["tableCount"] == 12
    assert summary["totalRows"] == 12
    assert summary["matchingTables"] == 12


def test_inventory_reconciliation():
    result, _ = execute_query((monitoring_response(),))

    assert len(result["inventory"]) == 12

    assert all(item["matchesPublication"] for item in result["inventory"])

    assert (
        sum(item["rowCount"] for item in result["inventory"])
        == result["summary"]["totalRows"]
    )


def test_publication_history():
    result, _ = execute_query((monitoring_response(),))

    assert len(result["publications"]) == 1

    assert (
        result["latestPublication"]["executionId"]
        == result["publications"][0]["executionId"]
    )


def test_approved_sales_states():
    result, _ = execute_query((monitoring_response(),))

    assert result["approvedSalesStates"] == ["A"]


def test_inventory_mismatch():
    payload = monitoring_response()

    payload["inventory"][0].update(
        rowCount=2,
        difference=1,
        matchesPublication=False,
    )

    payload["summary"].update(
        totalRows=13,
        dimensionRows=9,
        matchingTables=11,
        mismatchedTables=1,
    )

    result, _ = execute_query((payload,))

    assert result == payload
    assert result["summary"]["mismatchedTables"] == 1


def test_missing_publication():
    payload = monitoring_response()

    payload["latestPublication"] = None
    payload["publications"] = []

    payload["summary"].update(
        publicationCount=0,
        matchingTables=0,
        mismatchedTables=0,
        unverifiedTables=12,
    )

    for item in payload["inventory"]:
        item.update(
            publishedRows=None,
            difference=None,
            matchesPublication=None,
        )

    result, _ = execute_query((payload,))

    assert result == payload
    assert result["latestPublication"] is None
    assert result["summary"]["unverifiedTables"] == 12


def test_missing_table_audit():
    payload = monitoring_response()

    table = payload["inventory"][0]["tableName"]

    del payload["publications"][0]["rowCounts"][table]

    payload["inventory"][0].update(
        publishedRows=None,
        difference=None,
        matchesPublication=None,
    )

    payload["summary"].update(
        matchingTables=11,
        unverifiedTables=1,
    )

    result, _ = execute_query((payload,))

    assert result == payload


def test_empty_sales_policy():
    payload = monitoring_response()
    payload["approvedSalesStates"] = []

    result, _ = execute_query((payload,))

    assert result["approvedSalesStates"] == []


def test_query_without_filters():
    _, cursor = execute_query((monitoring_response(),))

    cursor.execute.assert_called_once_with("SELECT dw.lakehouse_status()")


@pytest.mark.parametrize(
    "row",
    [None, (None,), ("invalid",), ([],)],
)
def test_invalid_database_response(row):
    with pytest.raises(RuntimeError):
        execute_query(row)


@pytest.mark.parametrize(
    "key",
    [
        "checkedAt",
        "summary",
        "inventory",
        "publications",
        "latestPublication",
        "approvedSalesStates",
    ],
)
def test_missing_required_field(key):
    payload = monitoring_response()
    del payload[key]

    with pytest.raises(RuntimeError):
        execute_query((payload,))


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("checkedAt", 123),
        ("summary", []),
        ("inventory", {}),
        ("publications", {}),
        ("latestPublication", []),
        ("approvedSalesStates", {}),
    ],
)
def test_invalid_field_type(key, value):
    payload = monitoring_response()
    payload[key] = value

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
        get_lakehouse_status()


def monitoring_event(parameters=None):
    return {
        "httpMethod": "GET",
        "path": "/lakehouse/status",
        "queryStringParameters": parameters,
    }


def test_http_success():
    payload = monitoring_response()

    with patch(
        "backend.handler.get_lakehouse_status",
        return_value=payload,
    ) as service:
        response = lambda_handler(
            monitoring_event(),
            None,
        )

    assert response["statusCode"] == 200
    assert json.loads(response["body"]) == payload
    service.assert_called_once_with()


def test_http_rejects_filters():
    with patch("backend.handler.get_lakehouse_status") as service:
        response = lambda_handler(
            monitoring_event({"city": "Bogota"}),
            None,
        )

    assert response["statusCode"] == 400
    service.assert_not_called()


def test_http_service_unavailable():
    with patch(
        "backend.handler.get_lakehouse_status",
        side_effect=ConnectionError("Unavailable"),
    ):
        response = lambda_handler(
            monitoring_event(),
            None,
        )

    assert response["statusCode"] == 503

    assert json.loads(response["body"]) == {
        "error": "Lakehouse status unavailable",
    }
