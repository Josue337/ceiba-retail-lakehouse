"""Retail analytics API entry point."""

import logging

from backend.responses import json_response
from backend.sales import get_sales_summary, parse_filters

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

    if method == "GET" and path == "/sales/summary":
        try:
            filters = parse_filters(event.get("queryStringParameters"))
        except ValueError:
            return json_response(
                400,
                {"error": "Invalid sales filters"},
            )

        try:
            return json_response(
                200,
                get_sales_summary(filters),
            )
        except Exception as exc:
            logger.error(
                "Sales summary unavailable: %s",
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
