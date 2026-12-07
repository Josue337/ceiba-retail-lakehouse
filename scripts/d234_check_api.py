"""Validate the D23.4 REST deployment against the frontend and Neon DW contracts."""

import argparse
import json
import re
import sys
from calendar import monthrange
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from time import monotonic, sleep
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

import boto3
import psycopg
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.exceptions import BotoCoreError, ClientError

from pipelines.gold.connection import connect_warehouse, read_secret
from scripts.d22_gold_ops import REGION

BASE = "https://y7s7070fsb.execute-api.us-east-2.amazonaws.com/dev"
CONTRACT = Path(__file__).resolve().parents[1] / "backend" / "ENDPOINTS.md"
START, END = date(2026, 7, 1), date(2026, 8, 31)
MAX_BYTES = 4_500_000
MAX_SECONDS = 15
TABLES = {
    "dim_fecha",
    "dim_hora",
    "dim_tienda",
    "dim_producto",
    "dim_cliente",
    "dim_canal",
    "dim_medio_pago",
    "dim_horario_tienda",
    "fact_factura",
    "fact_ventas",
    "fact_pagos",
    "fact_metas",
}
NUMERIC_NULLS = {
    "latitude",
    "longitude",
    "areaM2",
    "salesPerM2",
    "privateLabelShare",
    "share",
    "achievement",
    "gap",
    "target",
}
NUMERIC_FIELDS = NUMERIC_NULLS | {
    "amount",
    "averageFrequency",
    "averagePayment",
    "averageSpend",
    "averageTicket",
    "comparableSales",
    "difference",
    "invoiceAmount",
    "paymentAmount",
    "privateLabelSales",
    "quantity",
    "recurrenceRate",
    "sales",
    "salesWithoutTarget",
    "totalAmount",
    "totalSales",
    "totalTarget",
    "units",
    "unitsPerTicket",
}
TEXT_NULLS = {
    "city",
    "department",
    "region",
    "brandCode",
    "brand",
    "category",
    "categoryCode",
    "unitOfMeasure",
}
INVOICES = """
SELECT f.factura_id, f.total, f.cliente_id
FROM dw.fact_factura f
JOIN dw.dim_fecha d USING (fecha_id)
JOIN dw.dim_tienda t USING (tienda_id)
WHERE f.estado = 'E' AND d.fecha BETWEEN %(start)s AND %(end)s
  AND (%(city)s::text IS NULL OR t.municipio = %(city)s)
  AND (%(store)s::text IS NULL OR t.cod_tienda = %(store)s)
"""
SUMMARY = f"""
WITH invoices AS ({INVOICES})
SELECT coalesce(sum(total), 0), count(*), coalesce(round(avg(total), 2), 0),
       count(DISTINCT cliente_id)
FROM invoices
"""
PAYMENTS = f"""
WITH invoices AS ({INVOICES}), paid AS (
    SELECT f.factura_id, sum(p.valor) AS amount, count(*) AS payments
    FROM invoices f JOIN dw.fact_pagos p USING (factura_id)
    GROUP BY f.factura_id
)
SELECT count(*), coalesce(sum(f.total), 0), coalesce(sum(p.amount), 0),
       coalesce(sum(p.amount), 0) - coalesce(sum(f.total), 0),
       count(*) FILTER (WHERE p.factura_id IS NULL),
       count(*) FILTER (WHERE f.total <> coalesce(p.amount, 0)),
       count(p.factura_id), coalesce(sum(p.payments), 0)
FROM invoices f LEFT JOIN paid p USING (factura_id)
"""


class CheckError(ValueError):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def require(condition, label):
    if not condition:
        raise CheckError(label)


def document_examples():
    pattern = r"^### GET (/\S+)\n(?:(?!^### ).)*?```json\n(.*?)\n```"
    examples = dict(re.findall(pattern, CONTRACT.read_text(), re.M | re.S))
    require(
        len(examples) == 10 and "/health" in examples,
        "Expected ten documented GET contracts",
    )
    return {
        path: json.loads(example, parse_float=Decimal)
        for path, example in examples.items()
    }


def compatible(value, sample, field=""):
    if value is None:
        return sample is None or field in NUMERIC_NULLS | TEXT_NULLS | {
            "mainMethod",
            "latestPublication",
            "isPrivateLabel",
            "startDate",
            "endDate",
            "publishedRows",
            "difference",
            "matchesPublication",
        }
    if isinstance(sample, dict):
        if field == "rowCounts":
            return (
                isinstance(value, dict)
                and set(value) == TABLES
                and all(type(n) is int for n in value.values())
            )
        return isinstance(value, dict) and all(
            k in value and compatible(value[k], v, k) for k, v in sample.items()
        )
    if isinstance(sample, list):
        return isinstance(value, list) and all(
            compatible(item, sample[0], field) for item in value
        )
    if field in {"date", "month"}:
        return isinstance(value, str) and re.fullmatch(
            r"\d{4}-\d{2}" + (r"-\d{2}" if field == "date" else ""), value
        )
    if field in {"checkedAt", "publishedAt"}:
        return (
            isinstance(value, str)
            and datetime.fromisoformat(value).utcoffset() is not None
        )
    if field in {"matchesPublication", "isPrivateLabel"}:
        return type(value) is bool
    if field in {"publishedRows", "rowCount"}:
        return type(value) is int
    if field in NUMERIC_FIELDS or isinstance(sample, Decimal):
        return type(value) in (Decimal, int)
    if field in TEXT_NULLS:
        return isinstance(value, str)
    return type(value) is type(sample)


def reject_constant(_value):
    raise CheckError("Non-finite JSON number")


class Api:
    def __init__(self, profile):
        self.session = boto3.Session(profile_name=profile, region_name=REGION)
        self.credentials = self.session.get_credentials()
        require(self.credentials is not None, "AWS credentials unavailable")
        self.opener = build_opener(NoRedirect)
        self.next_request = 0
        self.over_budget = []

    def get(self, path, label, expected, params=(), signed=True):
        url = BASE + path
        if params:
            # API Gateway canonicalizes query spaces as %20 for SigV4.
            url += "?" + urlencode(params, quote_via=quote)
        sleep(max(0, self.next_request - monotonic()))
        headers = {}
        if signed:
            request = AWSRequest(method="GET", url=url)
            SigV4Auth(
                self.credentials.get_frozen_credentials(), "execute-api", REGION
            ).add_auth(request)
            headers = dict(request.headers)
        start = monotonic()
        self.next_request = start + 0.65
        try:
            response = self.opener.open(
                Request(url, headers=headers), timeout=MAX_SECONDS
            )
        except HTTPError as error:
            response = error
        with response:
            body = response.read(MAX_BYTES + 1)
            content_type = response.headers.get_content_type()
            status = response.code
        elapsed = monotonic() - start
        print(
            f"GET {path} {label} HTTP {status} {elapsed:.3f}s {len(body)} bytes",
            flush=True,
        )
        require(status == expected, f"{path} {label} expected HTTP {expected}")
        if elapsed >= MAX_SECONDS or len(body) > MAX_BYTES:
            self.over_budget.append(f"{path} {label}")
        require(
            len(body) <= MAX_BYTES, f"{path} {label} exceeds the response size limit"
        )
        if expected == 403:
            return None
        require(content_type == "application/json", f"{path} {label} expected JSON")
        payload = json.loads(body, parse_float=Decimal, parse_constant=reject_constant)
        if expected == 400:
            require(
                isinstance(payload, dict) and isinstance(payload.get("error"), str),
                f"{path} invalid error contract",
            )
        return payload


def money_matches(left, right):
    # The handler emits IEEE 754 numbers. Compare aggregate COP to the cent.
    return abs(Decimal(left) - Decimal(right)) < Decimal("0.01")


def compare_summary(cursor, response, start, end, city=None, store=None):
    cursor.execute(SUMMARY, {"start": start, "end": end, "city": city, "store": store})
    sales, invoices, ticket, customers = cursor.fetchone()
    require(
        money_matches(response["totalSales"], sales)
        and response["invoiceCount"] == invoices
        and money_matches(response["averageTicket"], ticket)
        and response["customerCount"] == customers,
        "Sales Summary differs from independent SQL",
    )


def check_payments(cursor, response):
    cursor.execute(PAYMENTS, {"start": START, "end": END, "city": None, "store": None})
    invoices, billed, paid, difference, missing, mismatched, with_payments, count = (
        cursor.fetchone()
    )
    reconciliation, summary = response["reconciliation"], response["summary"]
    require(
        all(
            money_matches(reconciliation[key], value)
            for key, value in {
                "invoiceAmount": billed,
                "paymentAmount": paid,
                "difference": difference,
                "invoiceCount": invoices,
                "missingPaymentCount": missing,
                "mismatchedInvoiceCount": mismatched,
            }.items()
        ),
        "Payment reconciliation differs from independent SQL",
    )
    require(
        summary["invoiceCount"] == with_payments
        and summary["paymentCount"] == count
        and money_matches(summary["totalAmount"], paid),
        "Payment totals differ from independent SQL",
    )


def check_targets(response, start, end, total):
    scope = response["scope"]
    require(
        scope["startDate"] == start.isoformat()
        and scope["endDate"] == end.isoformat()
        and scope["completeMonthsOnly"]
        and not scope["targetProration"],
        "Invalid target scope",
    )
    comparable_sales = comparable_target = Decimal(0)
    comparable_count = 0
    for row in response["details"]:
        month = date.fromisoformat(row["month"] + "-01")
        last_day = month.replace(day=monthrange(month.year, month.month)[1])
        partial = start > month or end < last_day
        target = row["target"]
        valid = target is not None and target > 0
        status = "no_target"
        if valid:
            status = (
                "partial_period"
                if partial
                else ("achieved" if row["sales"] >= target else "below_target")
            )
        require(
            (row["validTarget"], row["partialMonth"], row["comparable"], row["status"])
            == (valid, partial, valid and not partial, status),
            "Invalid store/month target rule",
        )
        if row["comparable"]:
            comparable_count += 1
            comparable_sales += row["sales"]
            comparable_target += target
            require(
                row["achievement"] is not None
                and row["gap"] is not None
                and money_matches(row["gap"], row["sales"] - target)
                and money_matches(
                    row["achievement"], 100 * Decimal(row["sales"]) / Decimal(target)
                ),
                "Invalid target achievement or gap",
            )
        else:
            require(
                row["achievement"] is None and row["gap"] is None,
                "Non-comparable target has comparison metrics",
            )
    summary = response["summary"]
    require(
        summary["comparableStoreMonths"] == comparable_count
        and money_matches(summary["totalTarget"], comparable_target)
        and money_matches(summary["comparableSales"], comparable_sales)
        and money_matches(summary["totalSales"], total),
        "Invalid target aggregates",
    )


def check_inventory(status):
    rows = status["inventory"]
    counts = {row["tableName"]: row["rowCount"] for row in rows}
    publication = status["latestPublication"]
    require(
        len(rows) == 12
        and set(counts) == TABLES
        and status["approvedSalesStates"] == ["E"]
        and status["summary"]["tableCount"] == 12
        and status["summary"]["totalRows"] == sum(counts.values())
        and publication is not None,
        "Invalid Gold inventory",
    )
    receipt = next(
        (
            p["rowCounts"]
            for p in status["publications"]
            if p["executionId"] == publication["executionId"]
        ),
        None,
    )
    require(
        receipt == counts
        and all(
            row["matchesPublication"] is True
            and row["difference"] == 0
            and row["publishedRows"] == row["rowCount"]
            and row["tableType"]
            == ("dimension" if row["tableName"].startswith("dim_") else "fact")
            for row in rows
        ),
        "Gold inventory differs from its receipt",
    )


def connect_reconciliation(args, session):
    if args.db_secret_id:
        secret = read_secret(
            session.client("secretsmanager"),
            args.db_secret_id,
            version_id=args.db_secret_version,
        )
        connection = connect_warehouse(secret, "/etc/ssl/certs/ca-certificates.crt")
    else:
        connection = psycopg.connect(
            service=args.db_service,
            sslmode="verify-full",
            channel_binding="require",
            connect_timeout=10,
        )
    connection.read_only = True
    return connection


def check(args):
    examples = document_examples()
    api = Api(args.profile)
    health = api.get("/health", "public", 200, signed=False)
    require(health == examples["/health"], "Invalid Health response")
    query = {"startDate": START, "endDate": END}
    data = {}
    for path, example in examples.items():
        if path == "/health":
            continue
        filtered = path not in {"/sales/filters", "/lakehouse/status"}
        params = query if filtered else {}
        api.get(path, "unsigned", 403, params, signed=False)
        data[path] = api.get(path, "signed", 200, params)
        require(
            compatible(data[path], example),
            f"{path} violates the documented JSON contract",
        )
        api.get(path, "unknown", 400, [("unexpected", "1")])
        api.get(path, "duplicate", 400, [("startDate", START), ("startDate", END)])
        if filtered:
            api.get(path, "bad date", 400, [("startDate", "2026-07-32")])

    summary = data["/sales/summary"]
    require(
        summary["invoiceCount"] > 0, "Expected approved sales in the official period"
    )
    temporal = data["/sales/temporal"]
    for name, rows in [
        *temporal.items(),
        ("stores", data["/sales/geography"]["stores"]),
    ]:
        require(
            sum(row["invoiceCount"] for row in rows) == summary["invoiceCount"]
            and money_matches(sum(row["sales"] for row in rows), summary["totalSales"]),
            f"{name} totals differ from Sales Summary",
        )

    # A positive July target exercises the partial-period rule.
    store = next(
        (
            row
            for row in data["/sales/targets"]["details"]
            if row["month"] == "2026-07" and row["validTarget"] and row["city"]
        ),
        None,
    )
    require(store is not None, "No July store with a city and a positive target")
    partial_start = START.replace(day=2)
    filtered = {
        "startDate": partial_start,
        "endDate": START.replace(day=15),
        "city": store["city"],
        "storeId": store["storeId"],
    }
    filtered_summary = api.get(
        "/sales/summary", "valid date, city and store", 200, filtered
    )
    require(
        compatible(filtered_summary, examples["/sales/summary"]),
        "Invalid filtered Summary response",
    )
    partial = api.get("/sales/targets", "partial month", 200, filtered)
    require(
        compatible(partial, examples["/sales/targets"]),
        "Invalid partial Targets response",
    )
    require(
        any(row["status"] == "partial_period" for row in partial["details"]),
        "Expected a partial store/month",
    )
    api.get(
        "/sales/summary", "inverted dates", 400, {"startDate": END, "endDate": START}
    )
    api.get("/sales/summary", "blank store", 400, {"storeId": " "})
    check_targets(data["/sales/targets"], START, END, summary["totalSales"])
    check_targets(
        partial, partial_start, filtered["endDate"], filtered_summary["totalSales"]
    )
    check_inventory(data["/lakehouse/status"])

    with (
        connect_reconciliation(args, api.session) as conn,
        conn.cursor() as cursor,
    ):
        cursor.execute("SET LOCAL statement_timeout = '10s'")
        cursor.execute(
            "SELECT current_database(), current_setting('transaction_read_only')"
        )
        require(
            cursor.fetchone() == ("ceiba_dw", "on"),
            "Expected ceiba_dw in read-only mode",
        )
        compare_summary(cursor, summary, START, END)
        compare_summary(
            cursor,
            filtered_summary,
            partial_start,
            filtered["endDate"],
            store["city"],
            store["storeId"],
        )
        check_payments(cursor, data["/sales/payments"])
    require(
        not api.over_budget,
        "Proxy latency budget exceeded for " + ", ".join(api.over_budget),
    )
    print("D23.4 API contract and independent SQL checks passed.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", default="ceiba")
    database = parser.add_mutually_exclusive_group()
    database.add_argument(
        "--db-service",
        default="ceiba_dw_admin",
        help="Existing libpq service for independent SELECTs",
    )
    database.add_argument(
        "--db-secret-id", help="Existing ETL secret ARN for independent SELECTs"
    )
    parser.add_argument(
        "--db-secret-version", help="Official D23.3 ETL secret VersionId"
    )
    parser.add_argument(
        "--confirm-deployed",
        required=True,
        action="store_true",
        help="Confirm the full API deployment has been authorized and completed",
    )
    args = parser.parse_args()
    if bool(args.db_secret_id) != bool(args.db_secret_version):
        parser.error("--db-secret-id and --db-secret-version must be supplied together")
    try:
        check(args)
    except CheckError as error:
        sys.exit(f"FAIL: {error}")
    except (ValueError, psycopg.Error, BotoCoreError, ClientError, OSError) as error:
        sys.exit(f"FAIL: {type(error).__name__}")


if __name__ == "__main__":
    main()
