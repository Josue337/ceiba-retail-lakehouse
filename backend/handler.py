"""Retail analytics API entry point."""

import logging

from backend.responses import json_response
from backend.sales import (
    get_customer_analytics,
    get_dashboard_filters,
    get_lakehouse_status,
    get_payment_analytics,
    get_product_analytics,
    get_sales_geography,
    get_sales_summary,
    get_sales_temporal,
    get_target_analytics,
    parse_filters,
)

logger = logging.getLogger(__name__)


def lambda_handler(event, context):
    method = event.get("httpMethod")
    path = event.get("path")

    if method == "GET" and path == "/health":
        return json_response(
            200,
            {
                "status": "ok",
                "service": "ceiba-retail-api",
                "version": "0.1.0",
            },
        )

    sales_routes = {
        "/sales/summary": get_sales_summary,
        "/sales/temporal": get_sales_temporal,
        "/sales/geography": get_sales_geography,
        "/sales/customers": get_customer_analytics,
        "/sales/products": get_product_analytics,
        "/sales/payments": get_payment_analytics,
        "/sales/targets": get_target_analytics,
    }

    params = event.get("queryStringParameters")
    if method == "GET" and (
        path in sales_routes or path in {"/lakehouse/status", "/sales/filters"}
    ):
        multi_params = event.get("multiValueQueryStringParameters")
        if multi_params:
            if any(len(values) != 1 for values in multi_params.values()):
                return json_response(400, {"error": "Duplicate query parameters"})
            params = {
                **(params or {}),
                **{key: values[0] for key, values in multi_params.items()},
            }

    if method == "GET" and path == "/lakehouse/status":
        if params:
            return json_response(
                400,
                {"error": "Monitoring does not accept filters"},
            )

        try:
            return json_response(
                200,
                get_lakehouse_status(),
            )
        except Exception as exc:
            logger.error(
                "Lakehouse monitoring unavailable: %s",
                type(exc).__name__,
            )

            return json_response(
                503,
                {"error": "Lakehouse status unavailable"},
            )

    if method == "GET" and path == "/sales/filters":
        if params:
            return json_response(
                400,
                {"error": "Catalog does not accept filters"},
            )

        try:
            return json_response(
                200,
                get_dashboard_filters(),
            )
        except Exception as exc:
            logger.error(
                "Dashboard catalog unavailable: %s",
                type(exc).__name__,
            )

            return json_response(
                503,
                {"error": "Dashboard catalog unavailable"},
            )

    if method == "GET" and path in sales_routes:
        try:
            filters = parse_filters(params)
        except ValueError:
            return json_response(
                400,
                {"error": "Invalid sales filters"},
            )

        try:
            return json_response(
                200,
                sales_routes[path](filters),
            )
        except Exception as exc:
            logger.error(
                "Sales analytics unavailable: %s",
                type(exc).__name__,
            )

            return json_response(
                503,
                {"error": "Sales data unavailable"},
            )

    return json_response(
        404,
        {"error": "Not found"},
    )
