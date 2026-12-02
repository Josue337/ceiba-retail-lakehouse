"""Reconcile the SigV4 sales summary with direct, read-only SQL."""

import argparse
import json
import sys
from datetime import date
from decimal import Decimal
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import boto3
import psycopg
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.exceptions import BotoCoreError

from scripts.d22_gold_ops import DB_OPTIONS, REGION

URL = "https://y7s7070fsb.execute-api.us-east-2.amazonaws.com/dev/sales/summary"
FIELDS = ("totalSales", "invoiceCount", "averageTicket", "customerCount")

SUMMARY = """
SELECT COALESCE(SUM(f.total), 0),
       COUNT(*),
       COALESCE(ROUND(AVG(f.total), 2), 0),
       COUNT(DISTINCT f.cliente_id)
FROM dw.fact_factura AS f
JOIN dw.dim_fecha AS d USING (fecha_id)
JOIN dw.estados_venta_aprobados AS e USING (estado)
WHERE d.fecha BETWEEN %s AND %s
"""


def check(args):
    if args.start_date > args.end_date:
        raise ValueError("Invalid date range")
    with (
        psycopg.connect(
            service=args.db_service,
            options=DB_OPTIONS,
            sslmode="verify-full",
            channel_binding="require",
            connect_timeout=15,
        ) as connection,
        connection.cursor() as cursor,
    ):
        cursor.execute(
            "SELECT current_database(), current_setting('transaction_read_only')"
        )
        if cursor.fetchone() != ("ceiba_dw", "on"):
            raise ValueError("Reconciliation requires ceiba_dw in read-only mode")
        cursor.execute("SELECT EXISTS (SELECT FROM dw.etl_gold_current)")
        if not cursor.fetchone()[0]:
            raise ValueError("The warehouse has no committed Gold pointer")
        cursor.execute(SUMMARY, (args.start_date, args.end_date))
        expected = dict(zip(FIELDS, cursor.fetchone(), strict=True))
    if expected["invoiceCount"] <= 0:
        raise ValueError("The date range has no approved sales to reconcile")

    query = urlencode({"startDate": args.start_date, "endDate": args.end_date})
    url = f"{URL}?{query}"
    try:
        with urlopen(url, timeout=15):
            raise ValueError("The analytical route accepted an unsigned request")
    except HTTPError as error:
        if error.code != 403:
            raise

    credentials = boto3.Session(region_name=REGION).get_credentials()
    if credentials is None:
        raise ValueError("No AWS credentials for the SigV4 request")
    signed = AWSRequest(method="GET", url=url)
    SigV4Auth(credentials.get_frozen_credentials(), "execute-api", REGION).add_auth(
        signed
    )
    request = Request(url, headers=dict(signed.headers))
    with urlopen(request, timeout=30) as response:
        if response.status != 200:
            raise ValueError("The signed request did not return HTTP 200")
        actual = json.load(response, parse_float=Decimal)
    if actual != expected:
        raise ValueError("API summary differs from independent SQL")
    print("Unsigned HTTP 403. Signed HTTP 200. Four sales metrics matched SQL.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--start-date", type=date.fromisoformat, default=date(2026, 7, 1)
    )
    parser.add_argument(
        "--end-date", type=date.fromisoformat, default=date(2026, 8, 31)
    )
    parser.add_argument("--db-service", default="ceiba_dw_admin")
    try:
        check(parser.parse_args())
    except HTTPError as error:
        sys.exit(f"HTTP {error.code}")
    except (psycopg.Error, BotoCoreError, OSError) as error:
        sys.exit(type(error).__name__)
    except ValueError as error:
        sys.exit(str(error))
