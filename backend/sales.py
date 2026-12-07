"""Query approved warehouse sales indicators."""

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from backend.database import connect_database

ALLOWED_FILTERS = {
    "startDate",
    "endDate",
    "city",
    "storeId",
}


def parse_filters(params):
    if params is None:
        params = {}

    if not isinstance(params, dict):
        raise ValueError("Invalid query parameters")

    if set(params) - ALLOWED_FILTERS:
        raise ValueError("Unsupported filter")

    def parse_date(name):
        value = params.get(name)

        if value is None:
            return None

        if not isinstance(value, str):
            raise ValueError("Invalid date")

        parsed = date.fromisoformat(value)

        if parsed.isoformat() != value:
            raise ValueError("Expected YYYY-MM-DD date")

        return parsed

    def parse_text(name):
        value = params.get(name)

        if value is None:
            return None

        if not isinstance(value, str):
            raise ValueError("Invalid text filter")

        value = value.strip()

        if not value or len(value) > 100 or "\x00" in value:
            raise ValueError("Invalid text filter")

        return value

    start = parse_date("startDate")
    end = parse_date("endDate")

    if start and end and start > end:
        raise ValueError("Invalid date range")

    return (
        start,
        end,
        parse_text("city"),
        parse_text("storeId"),
    )


def get_sales_summary(filters):
    with connect_database() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    total_sales,
                    invoice_count,
                    average_ticket,
                    customer_count
                FROM dw.sales_summary(
                    %s::date,
                    %s::date,
                    %s::text,
                    %s::text
                )
                """,
                filters,
            )

            row = cursor.fetchone()

            if row is None:
                raise RuntimeError("Sales summary unavailable")

    return {
        "totalSales": float(row[0]),
        "invoiceCount": int(row[1]),
        "averageTicket": float(row[2]),
        "customerCount": int(row[3]),
    }


def get_sales_temporal(filters):
    """Return aggregated temporal sales indicators."""
    result = {
        "daily": [],
        "monthly": [],
        "hourly": [],
        "heatmap": [],
    }

    with connect_database() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    granularity,
                    period,
                    weekday,
                    hour,
                    sales,
                    invoice_count
                FROM dw.sales_temporal(
                    %s::date,
                    %s::date,
                    %s::text,
                    %s::text
                )
                ORDER BY granularity, period, weekday, hour
                """,
                filters,
            )

            rows = cursor.fetchall()

    for granularity, period, weekday, hour, sales, count in rows:
        item = {
            "sales": float(sales),
            "invoiceCount": int(count),
        }

        if granularity == "daily":
            item["date"] = period

        elif granularity == "monthly":
            item["month"] = period

        elif granularity == "hourly":
            item["hour"] = hour

        elif granularity == "heatmap":
            item["weekday"] = weekday
            item["hour"] = hour

        else:
            raise RuntimeError("Unexpected temporal grouping")

        result[granularity].append(item)

    return result


def get_sales_geography(filters):
    """Return geographic sales indicators by store."""
    with connect_database() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    store_id,
                    store_name,
                    municipality_code,
                    city,
                    department,
                    region,
                    store_format,
                    latitude,
                    longitude,
                    area_m2,
                    sales,
                    invoice_count,
                    average_ticket,
                    sales_per_m2
                FROM dw.sales_geography(
                    %s::date,
                    %s::date,
                    %s::text,
                    %s::text
                )
                ORDER BY sales DESC, store_id
                """,
                filters,
            )

            rows = cursor.fetchall()

    def optional_number(value):
        return float(value) if value is not None else None

    stores = []

    for row in rows:
        stores.append(
            {
                "storeId": row[0],
                "storeName": row[1],
                "municipalityCode": row[2],
                "city": row[3],
                "department": row[4],
                "region": row[5],
                "storeFormat": row[6],
                "latitude": optional_number(row[7]),
                "longitude": optional_number(row[8]),
                "areaM2": optional_number(row[9]),
                "sales": float(row[10]),
                "invoiceCount": int(row[11]),
                "averageTicket": float(row[12]),
                "salesPerM2": optional_number(row[13]),
            }
        )

    return {"stores": stores}


def get_customer_analytics(filters):
    """Return aggregated customer purchasing indicators."""
    result = {
        "summary": None,
        "frequency": [],
        "monthly": [],
        "cities": [],
    }

    with connect_database() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    grouping_type,
                    label,
                    customer_count,
                    recurrent_count,
                    invoice_count,
                    sales
                FROM dw.customer_analytics(
                    %s::date,
                    %s::date,
                    %s::text,
                    %s::text
                )
                ORDER BY grouping_type, label
                """,
                filters,
            )

            rows = cursor.fetchall()

    for grouping, label, customers, recurrent, invoices, sales in rows:
        customer_count = int(customers)
        invoice_count = int(invoices)
        total_sales = float(sales)

        item = {
            "customerCount": customer_count,
            "invoiceCount": invoice_count,
            "sales": total_sales,
        }

        if grouping == "summary":
            recurrent_count = int(recurrent)

            result["summary"] = {
                **item,
                "recurrentCount": recurrent_count,
                "recurrenceRate": round(recurrent_count / customer_count * 100, 2)
                if customer_count
                else 0,
                "averageFrequency": round(invoice_count / customer_count, 2)
                if customer_count
                else 0,
                "averageTicket": float(
                    (sales / invoice_count).quantize(
                        Decimal("0.01"), rounding=ROUND_HALF_UP
                    )
                )
                if invoice_count
                else 0,
                "averageSpend": float(
                    (sales / customer_count).quantize(
                        Decimal("0.01"), rounding=ROUND_HALF_UP
                    )
                )
                if customer_count
                else 0,
            }

        elif grouping == "frequency":
            item["segment"] = label
            result["frequency"].append(item)

        elif grouping == "monthly":
            item["month"] = label
            result["monthly"].append(item)

        elif grouping == "city":
            item["city"] = label
            result["cities"].append(item)

        else:
            raise RuntimeError("Unexpected customer grouping")

    if result["summary"] is None:
        raise RuntimeError("Customer summary unavailable")

    result["cities"].sort(key=lambda item: (-item["customerCount"], item["city"]))

    return result


def get_product_analytics(filters):
    """Retrieve aggregated product analytics from the warehouse."""
    with connect_database() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT dw.product_analytics(
                    %s::date,
                    %s::date,
                    %s::text,
                    %s::text
                )
                """,
                filters,
            )
            row = cursor.fetchone()

    if row is None or not isinstance(row[0], dict):
        raise RuntimeError("Product analytics unavailable")

    result = row[0]

    if not isinstance(result.get("summary"), dict):
        raise RuntimeError("Product summary unavailable")

    required_arrays = (
        "categories",
        "brands",
        "products",
        "quantities",
        "privateLabels",
    )

    for key in required_arrays:
        if not isinstance(result.get(key), list):
            raise RuntimeError("Invalid product analytics response")

    return result


def get_payment_analytics(filters):
    """Retrieve payment analytics from the warehouse."""
    with connect_database() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT dw.payment_analytics(
                    %s::date,
                    %s::date,
                    %s::text,
                    %s::text
                )
                """,
                filters,
            )
            row = cursor.fetchone()

    if row is None or not isinstance(row[0], dict):
        raise RuntimeError("Payment analytics unavailable")

    result = row[0]

    for key in ("summary", "reconciliation"):
        if not isinstance(result.get(key), dict):
            raise RuntimeError("Invalid payment analytics response")

    for key in ("methods", "monthly"):
        if not isinstance(result.get(key), list):
            raise RuntimeError("Invalid payment analytics response")

    return result


def get_target_analytics(filters):
    """Retrieve commercial target analytics from the warehouse."""
    with connect_database() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT dw.target_analytics(
                    %s::date,
                    %s::date,
                    %s::text,
                    %s::text
                )
                """,
                filters,
            )

            row = cursor.fetchone()

    if row is None or not isinstance(row[0], dict):
        raise RuntimeError("Target analytics unavailable")

    result = row[0]

    for key in ("summary", "scope"):
        if not isinstance(result.get(key), dict):
            raise RuntimeError("Invalid target analytics response")

    for key in ("monthly", "stores", "details"):
        if not isinstance(result.get(key), list):
            raise RuntimeError("Invalid target analytics response")

    return result


def get_lakehouse_status():
    """Retrieve warehouse inventory and publication diagnostics."""
    with connect_database() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT dw.lakehouse_status()")
            row = cursor.fetchone()

    if row is None or not isinstance(row[0], dict):
        raise RuntimeError("Lakehouse status unavailable")

    result = row[0]

    if not isinstance(result.get("checkedAt"), str):
        raise RuntimeError("Invalid monitoring timestamp")

    if not isinstance(result.get("summary"), dict):
        raise RuntimeError("Invalid monitoring summary")

    for key in (
        "inventory",
        "publications",
        "approvedSalesStates",
    ):
        if not isinstance(result.get(key), list):
            raise RuntimeError("Invalid monitoring response")

    if "latestPublication" not in result:
        raise RuntimeError("Missing publication status")

    latest = result["latestPublication"]

    if latest is not None and not isinstance(latest, dict):
        raise RuntimeError("Invalid publication status")

    return result


def get_dashboard_filters():
    """Retrieve the warehouse store and city catalog."""
    with connect_database() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT dw.dashboard_filters()")
            row = cursor.fetchone()

    if row is None or not isinstance(row[0], dict):
        raise RuntimeError("Dashboard catalog unavailable")

    result = row[0]

    cities = result.get("cities")
    stores = result.get("stores")

    if not isinstance(cities, list) or not all(
        isinstance(city, str) and city.strip() for city in cities
    ):
        raise RuntimeError("Invalid city catalog")

    if not isinstance(stores, list):
        raise RuntimeError("Invalid store catalog")

    for store in stores:
        if not isinstance(store, dict):
            raise RuntimeError("Invalid store")

        if not all(
            isinstance(store.get(key), str) and store[key].strip()
            for key in ("id", "name")
        ):
            raise RuntimeError("Invalid store identity")

        if "city" not in store:
            raise RuntimeError("Missing store city")

        if store["city"] is not None and not isinstance(store["city"], str):
            raise RuntimeError("Invalid store city")

    return {
        "cities": cities,
        "stores": [
            {
                "id": store["id"],
                "name": store["name"],
                "city": store["city"],
            }
            for store in stores
        ],
    }
