from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest

from backend.sales import get_customer_analytics

FILTERS = (None, None, None, None)


def execute_analytics(rows, filters=FILTERS):
    """Execute customer analytics with simulated database rows."""
    connection = MagicMock()
    cursor = connection.cursor.return_value.__enter__.return_value
    cursor.fetchall.return_value = rows

    with patch("backend.sales.connect_database") as connect:
        connect.return_value.__enter__.return_value = connection
        result = get_customer_analytics(filters)

    return result, cursor


def test_customer_summary():
    rows = [
        ("summary", "total", 4, 2, 8, Decimal("400000")),
    ]

    result, _ = execute_analytics(rows)

    assert result["summary"] == {
        "customerCount": 4,
        "invoiceCount": 8,
        "sales": 400000,
        "recurrentCount": 2,
        "recurrenceRate": 50,
        "averageFrequency": 2,
        "averageTicket": 50000,
        "averageSpend": 100000,
    }


def test_customer_monetary_averages_round_like_postgres_numeric():
    rows = [("summary", "total", 2, 0, 2, Decimal("2.01"))]

    result, _ = execute_analytics(rows)

    assert result["summary"]["averageTicket"] == 1.01
    assert result["summary"]["averageSpend"] == 1.01


def test_customer_frequency_segments():
    rows = [
        ("summary", "total", 4, 3, 14, Decimal("700000")),
        ("frequency", "1", 1, 0, 1, Decimal("50000")),
        ("frequency", "2-3", 1, 1, 2, Decimal("100000")),
        ("frequency", "4-6", 1, 1, 4, Decimal("200000")),
        ("frequency", "7+", 1, 1, 7, Decimal("350000")),
    ]

    result, _ = execute_analytics(rows)

    frequency = result["frequency"]

    assert len(frequency) == 4

    assert {item["segment"] for item in frequency} == {"1", "2-3", "4-6", "7+"}

    assert (
        sum(item["customerCount"] for item in frequency)
        == result["summary"]["customerCount"]
    )

    assert (
        sum(item["invoiceCount"] for item in frequency)
        == result["summary"]["invoiceCount"]
    )

    assert sum(item["sales"] for item in frequency) == result["summary"]["sales"]


def test_customer_monthly_analytics():
    rows = [
        ("summary", "total", 3, 1, 4, Decimal("200000")),
        ("monthly", "2026-07", 2, None, 2, Decimal("100000")),
        ("monthly", "2026-08", 2, None, 2, Decimal("100000")),
    ]

    result, _ = execute_analytics(rows)

    assert len(result["monthly"]) == 2
    assert result["monthly"][0]["month"] == "2026-07"
    assert result["monthly"][1]["month"] == "2026-08"

    assert sum(item["customerCount"] for item in result["monthly"]) == 4

    assert result["summary"]["customerCount"] == 3


def test_customer_city_ranking():
    rows = [
        ("summary", "total", 3, 0, 3, Decimal("150000")),
        ("city", "Cali / Valle", 1, None, 1, Decimal("50000")),
        ("city", "Bogota / Bogota", 2, None, 2, Decimal("100000")),
    ]

    result, _ = execute_analytics(rows)

    assert result["cities"][0]["city"] == "Bogota / Bogota"
    assert result["cities"][0]["customerCount"] == 2
    assert result["cities"][1]["customerCount"] == 1


def test_customer_empty_period():
    rows = [
        ("summary", "total", 0, 0, 0, Decimal("0")),
    ]

    result, _ = execute_analytics(rows)

    assert all(value == 0 for value in result["summary"].values())
    assert result["frequency"] == []
    assert result["monthly"] == []
    assert result["cities"] == []


def test_customer_filters_forwarded():
    filters = (
        "2026-07-01",
        "2026-07-31",
        "Bogota",
        "TEST01",
    )

    rows = [
        ("summary", "total", 1, 0, 1, Decimal("50000")),
    ]

    _, cursor = execute_analytics(rows, filters)

    cursor.execute.assert_called_once()

    query, parameters = cursor.execute.call_args.args

    assert "dw.customer_analytics" in query
    assert parameters == filters


def test_customer_missing_summary():
    with pytest.raises(
        RuntimeError,
        match="Customer summary unavailable",
    ):
        execute_analytics([])


def test_customer_unknown_grouping():
    rows = [
        ("unexpected", "test", 1, 0, 1, Decimal("50000")),
    ]

    with pytest.raises(
        RuntimeError,
        match="Unexpected customer grouping",
    ):
        execute_analytics(rows)


def test_customer_database_unavailable():
    with patch(
        "backend.sales.connect_database",
        side_effect=ConnectionError("Database unavailable"),
    ):
        with pytest.raises(ConnectionError):
            get_customer_analytics(FILTERS)
