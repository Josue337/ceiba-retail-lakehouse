"""Extract only fields needed to diagnose bucket listings from local S3 access logs."""

import json
import re
import sys
from pathlib import Path
from urllib.parse import unquote

from scripts.diagnostics.emrfs.emrfs_diagnostic import ROOT, DiagnosticArgumentParser

REQUEST_ID = re.compile(r"[A-Z0-9]{16}")
# Parse the fixed fields before Request-URI. Quotes inside the URI are legal.
RECORD = re.compile(
    r"^\S+ +\S+ +\[[^\]\r\n]+\] +\S+ +\S+ +(?P<id>[A-Z0-9]{16}|-) +"
    r"REST\.(?P<verb>GET|HEAD)\.BUCKET +- +"
    r'(?:"(?P<method>GET|HEAD) (?P<uri>[^\r\n]*?) HTTP/[0-9]+(?:\.[0-9]+)?"|-|"-") +'
    r"(?P<status>[1-5][0-9]{2}|-) +(?P<error>[A-Z][A-Za-z0-9]{1,47}|-)(?=\s|$)"
)
BRONZE = f"{ROOT}/bronze/incremental"
LOT = f"{BRONZE}/lote=0[12]"
RUNS = f"{LOT}/runs"
RUN = f"{RUNS}/[a-f0-9]{{32}}"
TABLE = f"{RUN}/fuente=(?:cliente|factura|detalle_factura|pago_factura)"
TEMP = f"{ROOT}/artifacts/temp"
UUID = r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}"
SPARK_TEMP = (
    rf"/(?:_temporary|\.spark-staging-{UUID})"
    r"(?:/(?:_temporary|[0-9]{1,20}|attempt_[0-9mr_]{1,50}))*"
)
KNOWN_PREFIXES = (
    "artifacts",
    "artifacts/diagnostics",
    ROOT,
    f"{ROOT}/probe(?:/[a-f0-9]{{32}})?",
    rf"{ROOT}/releases(?:/[a-f0-9]{{64}}(?:/emrfs_diagnostic\.py)?)?",
    f"{ROOT}/bronze",
    BRONZE,
    LOT,
    RUNS,
    RUN,
    TABLE,
    f"{TABLE}/_SUCCESS",
    f"{RUN}{SPARK_TEMP}",
    f"{TABLE}{SPARK_TEMP}",
    f"{ROOT}/artifacts",
    TEMP,
    f"{TEMP}/bronze-incremental(?:/(?:spark-)?{UUID})?",
)
PREFIX = re.compile(r"(?:/?|(?:" + "|".join(KNOWN_PREFIXES) + r")(?:/|_\$folder\$)?)")
DELIMITER = re.compile(r"[/|:._~\-]?")
MAX_KEYS = re.compile(r"[0-9]{0,5}")
FIELDS = {
    "prefix": PREFIX,
    "delimiter": DELIMITER,
    "max-keys": MAX_KEYS,
    "list-type": re.compile("2"),
}
REDACTED = "[redacted]"


def query_fields(uri):
    fields = {}
    for parameter in uri.partition("?")[2].split("&"):
        key, _, value = parameter.partition("=")
        key = unquote(key)
        if key not in FIELDS:
            continue
        decoded = unquote(value)
        fields[key] = (
            decoded
            if key not in fields and FIELDS[key].fullmatch(decoded)
            else REDACTED
        )
    return fields


def read_record(line, request_id=None):
    match = RECORD.match(line)
    if match is None or (request_id is not None and match["id"] != request_id):
        return None
    if match["method"] and match["method"] != match["verb"]:
        return None

    uri = match["uri"]
    fields = query_fields(uri or "")
    if match["verb"] == "HEAD":
        operation = "HeadBucket"
    elif fields.get("list-type") == "2":
        operation = "ListObjectsV2"
    elif uri is not None and "list-type" not in fields:
        operation = "ListObjects"
    else:
        operation = "REST.GET.BUCKET"

    status = match["status"]
    return {
        "request_id": None if match["id"] == "-" else match["id"],
        "operation": operation,
        "http_status": None if status == "-" else int(status),
        "error_code": None if match["error"] == "-" else match["error"],
        "prefix": fields.get("prefix"),
        "delimiter": fields.get("delimiter"),
        "max_keys": fields.get("max-keys"),
    }


def main(argv=None):
    parser = DiagnosticArgumentParser(allow_abbrev=False)
    parser.add_argument("--request-id", help="Only print this S3 request ID")
    parser.add_argument("files", type=Path, nargs="+", help="Local S3 text log files")
    args = parser.parse_args(argv)
    if args.request_id and not REQUEST_ID.fullmatch(args.request_id):
        parser.error("Invalid request ID")

    found = False
    try:
        for path in args.files:
            with path.open(encoding="utf-8", errors="replace") as log:
                for line in log:
                    record = read_record(line, args.request_id)
                    if record is not None:
                        print(json.dumps(record, sort_keys=True))
                        found = True
    except OSError:
        print("Unable to read a local S3 access log", file=sys.stderr)
        return 2
    return 0 if found else 1


if __name__ == "__main__":
    sys.exit(main())
