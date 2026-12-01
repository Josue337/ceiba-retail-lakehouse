from backend.responses import json_response
from backend.sales import get_sales_summary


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
        return json_response(
            200,
            get_sales_summary(),
        )

    return json_response(
        404,
        {"error": "Not found"},
    )
