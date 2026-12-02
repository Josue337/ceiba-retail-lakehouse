"""Local-only HTTP adapter for development."""

import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import psycopg

from backend import sales
from backend.handler import lambda_handler
from backend.responses import json_response


def connect_local_database():
    return psycopg.connect(
        host="127.0.0.1",
        port=55432,
        dbname="ceiba_dw",
        user="ceiba_api",
        password=os.environ["LOCAL_DW_PASSWORD"],
        connect_timeout=5,
        application_name="ceiba-local-api",
        options=("-c default_transaction_read_only=on -c statement_timeout=10000"),
    )


class LocalHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        request = urlsplit(self.path)

        parameters = parse_qs(
            request.query,
            keep_blank_values=True,
        )

        if any(len(values) != 1 for values in parameters.values()):
            response = json_response(
                400,
                {"error": "Duplicate query parameters"},
            )
        else:
            event = {
                "httpMethod": "GET",
                "path": request.path,
                "queryStringParameters": {
                    key: values[0] for key, values in parameters.items()
                },
            }

            response = lambda_handler(event, None)

        body = response["body"].encode("utf-8")

        self.send_response(response["statusCode"])
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        return


def main():
    if not os.environ.get("LOCAL_DW_PASSWORD"):
        raise RuntimeError("LOCAL_DW_PASSWORD is required")

    sales.connect_database = connect_local_database

    with ThreadingHTTPServer(
        ("127.0.0.1", 8000),
        LocalHandler,
    ) as server:
        print("Local API: http://127.0.0.1:8000", flush=True)

        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("Local API stopped")


if __name__ == "__main__":
    main()
