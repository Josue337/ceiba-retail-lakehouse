from datetime import date
from unittest.mock import MagicMock, patch

import pytest

from backend.sales import get_target_analytics

FILTERS = (
    date(2026, 7, 1),
    date(2026, 7, 31),
    None,
    None,
)


def target_response():
    return {
        "summary": {
            "totalTarget": 100000,
            "comparableSales": 50000,
            "totalSales": 50000,
            "salesWithoutTarget": 0,
            "achievement": 50,
            "gap": -50000,
            "storeCount": 1,
            "achievedStoreCount": 0,
            "belowTargetStoreCount": 1,
            "noTargetStoreCount": 0,
            "partialStoreCount": 0,
            "comparableStoreMonths": 1,
            "missingTargetStoreMonths": 0,
            "partialStoreMonths": 0,
        },
        "monthly": [
            {
                "month": "2026-07",
                "target": 100000,
                "comparableSales": 50000,
                "totalSales": 50000,
                "comparableStores": 1,
                "missingTargetStores": 0,
                "partialMonth": False,
                "achievement": 50,
            }
        ],
        "stores": [
            {
                "storeId": "TEST01",
                "storeName": "Tienda prueba",
                "city": "Bogota",
                "target": 100000,
                "comparableSales": 50000,
                "totalSales": 50000,
                "invoiceCount": 1,
                "comparableMonths": 1,
                "missingTargetMonths": 0,
                "partialMonths": 0,
                "achievement": 50,
                "gap": -50000,
                "status": "below_target",
            }
        ],
        "details": [
            {
                "storeId": "TEST01",
                "storeName": "Tienda prueba",
                "city": "Bogota",
                "month": "2026-07",
                "target": 100000,
                "sales": 50000,
                "invoiceCount": 1,
                "validTarget": True,
                "partialMonth": False,
                "comparable": True,
                "achievement": 50,
                "gap": -50000,
                "status": "below_target",
            }
        ],
        "scope": {
            "startDate": "2026-07-01",
            "endDate": "2026-07-31",
            "completeMonthsOnly": True,
            "hasPartialMonths": False,
            "targetProration": False,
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
        result = get_target_analytics(filters)

    return result, cursor


def test_target_summary():
    result, _ = execute_query((target_response(),))

    assert result["summary"]["totalTarget"] == 100000
    assert result["summary"]["comparableSales"] == 50000
    assert result["summary"]["achievement"] == 50
    assert result["summary"]["gap"] == -50000


def test_monthly_targets():
    result, _ = execute_query((target_response(),))

    assert result["monthly"][0]["month"] == "2026-07"
    assert result["monthly"][0]["target"] == 100000
    assert result["monthly"][0]["achievement"] == 50


def test_store_classification():
    result, _ = execute_query((target_response(),))

    assert result["stores"][0]["status"] == "below_target"
    assert result["stores"][0]["storeId"] == "TEST01"


def test_target_detail():
    result, _ = execute_query((target_response(),))

    detail = result["details"][0]

    assert detail["validTarget"] is True
    assert detail["comparable"] is True
    assert detail["partialMonth"] is False


def test_scope_policy():
    result, _ = execute_query((target_response(),))

    assert result["scope"]["completeMonthsOnly"] is True
    assert result["scope"]["targetProration"] is False


def test_partial_period():
    payload = target_response()

    payload["summary"].update(
        totalTarget=0,
        comparableSales=0,
        achievement=None,
        gap=None,
        belowTargetStoreCount=0,
        partialStoreCount=1,
        comparableStoreMonths=0,
        partialStoreMonths=1,
    )

    payload["scope"].update(
        endDate="2026-07-10",
        hasPartialMonths=True,
    )

    payload["monthly"][0].update(
        target=None,
        comparableSales=0,
        comparableStores=0,
        partialMonth=True,
        achievement=None,
    )

    payload["stores"][0].update(
        target=None,
        comparableSales=0,
        comparableMonths=0,
        partialMonths=1,
        achievement=None,
        gap=None,
        status="partial_period",
    )

    payload["details"][0].update(
        partialMonth=True,
        comparable=False,
        achievement=None,
        gap=None,
        status="partial_period",
    )

    result, _ = execute_query(
        (payload,),
        (date(2026, 7, 1), date(2026, 7, 10), None, None),
    )

    assert result == payload
    assert result["summary"]["achievement"] is None
    assert result["summary"]["totalSales"] == 50000
    assert result["details"][0]["target"] == 100000


def test_empty_period():
    payload = target_response()

    payload["summary"] = {
        key: None if key in ("achievement", "gap") else 0 for key in payload["summary"]
    }

    payload["monthly"] = []
    payload["stores"] = []
    payload["details"] = []

    payload["scope"].update(
        startDate="2026-09-01",
        endDate="2026-09-30",
    )

    result, _ = execute_query(
        (payload,),
        (date(2026, 9, 1), date(2026, 9, 30), None, None),
    )

    assert result == payload
    assert result["summary"]["achievement"] is None
    assert result["summary"]["storeCount"] == 0


@pytest.mark.parametrize("target", [None, 0, -1000])
def test_non_comparable_target(target):
    payload = target_response()

    payload["summary"].update(
        totalTarget=0,
        comparableSales=0,
        salesWithoutTarget=50000,
        achievement=None,
        gap=None,
        belowTargetStoreCount=0,
        noTargetStoreCount=1,
        comparableStoreMonths=0,
        missingTargetStoreMonths=1,
    )

    payload["monthly"][0].update(
        target=None,
        comparableSales=0,
        comparableStores=0,
        missingTargetStores=1,
        achievement=None,
    )

    payload["stores"][0].update(
        target=None,
        comparableSales=0,
        comparableMonths=0,
        missingTargetMonths=1,
        achievement=None,
        gap=None,
        status="no_target",
    )

    payload["details"][0].update(
        target=target,
        validTarget=False,
        comparable=False,
        achievement=None,
        gap=None,
        status="no_target",
    )

    result, _ = execute_query((payload,))

    assert result == payload
    assert result["summary"]["salesWithoutTarget"] == 50000
    assert result["summary"]["achievement"] is None


def test_target_without_sales():
    payload = target_response()

    payload["summary"].update(
        comparableSales=0,
        totalSales=0,
        achievement=0,
        gap=-100000,
    )

    payload["monthly"][0].update(
        comparableSales=0,
        totalSales=0,
        achievement=0,
    )

    payload["stores"][0].update(
        comparableSales=0,
        totalSales=0,
        invoiceCount=0,
        achievement=0,
        gap=-100000,
    )

    payload["details"][0].update(
        sales=0,
        invoiceCount=0,
        achievement=0,
        gap=-100000,
    )

    result, _ = execute_query((payload,))

    assert result == payload
    assert result["summary"]["achievement"] == 0
    assert result["summary"]["belowTargetStoreCount"] == 1


def test_target_achieved():
    payload = target_response()

    payload["summary"].update(
        comparableSales=120000,
        totalSales=120000,
        achievement=120,
        gap=20000,
        achievedStoreCount=1,
        belowTargetStoreCount=0,
    )

    payload["monthly"][0].update(
        comparableSales=120000,
        totalSales=120000,
        achievement=120,
    )

    payload["stores"][0].update(
        comparableSales=120000,
        totalSales=120000,
        achievement=120,
        gap=20000,
        status="achieved",
    )

    payload["details"][0].update(
        sales=120000,
        achievement=120,
        gap=20000,
        status="achieved",
    )

    result, _ = execute_query((payload,))

    assert result == payload
    assert result["summary"]["achievement"] == 120


def test_filters_forwarded():
    filters = (
        date(2026, 7, 1),
        date(2026, 7, 31),
        "Bogota",
        "TEST01",
    )

    _, cursor = execute_query(
        (target_response(),),
        filters,
    )

    cursor.execute.assert_called_once()

    sql, parameters = cursor.execute.call_args.args

    assert "dw.target_analytics" in sql
    assert parameters == filters


@pytest.mark.parametrize(
    "row",
    [None, (None,), ("invalid",), ([],)],
)
def test_invalid_database_response(row):
    with pytest.raises(RuntimeError):
        execute_query(row)


@pytest.mark.parametrize(
    "key",
    ["summary", "scope", "monthly", "stores", "details"],
)
def test_missing_required_field(key):
    payload = target_response()
    del payload[key]

    with pytest.raises(RuntimeError):
        execute_query((payload,))


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("summary", []),
        ("scope", []),
        ("monthly", {}),
        ("stores", {}),
        ("details", {}),
    ],
)
def test_invalid_field_type(key, value):
    payload = target_response()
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
        get_target_analytics(FILTERS)
