"""Parse S3 access log fixtures without returning raw records."""

import json
from urllib.parse import quote

import pytest

from scripts.diagnostics.emrfs.emrfs_diagnostic import ROOT, S3_REQUEST_ID
from scripts.diagnostics.emrfs.read_s3_access_logs import main, read_record

REQUEST_ID = "ABCDEFGH12345678"
RUN = f"{ROOT}/bronze/incremental/lote=01/runs/{'a' * 32}"


def access_log(
    request,
    *,
    operation="REST.GET.BUCKET",
    request_id=REQUEST_ID,
    code="403 AccessDenied",
    key="-",
):
    return (
        "owner-sentinel diag-source [01/Dec/2026:10:20:30 +0000] "
        f"192.0.2.4 requester-sentinel {request_id} {operation} {key} "
        f'{request} {code} 80 - 5 4 "-" "agent-sentinel" extended-id '
        "SigV4 TLS_AES_128_GCM_SHA256 AuthHeader hostname TLSv1.3 - - us-east-2"
    )


def test_denied_v2_decodes_only_listing_fields():
    prefix = quote(RUN + "/", safe="")
    line = access_log(
        f'"GET /?list-type=2&prefix={prefix}&delimiter=%2F&max-keys=01'
        '&continuation-token=secret-sentinel HTTP/1.1"'
    )
    assert read_record(line) == {
        "request_id": REQUEST_ID,
        "operation": "ListObjectsV2",
        "http_status": 403,
        "error_code": "AccessDenied",
        "prefix": RUN + "/",
        "delimiter": "/",
        "max_keys": "01",
    }


@pytest.mark.parametrize(
    ("request_line", "operation", "prefix", "delimiter", "max_keys"),
    [
        ('"GET /?prefix=&delimiter=&max-keys= HTTP/1.1"', "ListObjects", "", "", ""),
        ('"GET /?max-keys=1 HTTP/1.1"', "ListObjects", None, None, "1"),
        ('"GET /?prefix=%2F HTTP/1.1"', "ListObjects", "/", None, None),
        ("-", "REST.GET.BUCKET", None, None, None),
        ('"-"', "REST.GET.BUCKET", None, None, None),
        (
            f'"GET /?prefix={RUN}_%24folder%24 HTTP/1.1"',
            "ListObjects",
            RUN + "_$folder$",
            None,
            None,
        ),
        (
            f'"GET /?list-type=2&prefix={ROOT}/probe/{"c" * 32}/ HTTP/1.1"',
            "ListObjectsV2",
            f"{ROOT}/probe/{'c' * 32}/",
            None,
            None,
        ),
    ],
)
def test_listing_preserves_blank_absent_and_folder_marker(
    request_line,
    operation,
    prefix,
    delimiter,
    max_keys,
):
    record = read_record(access_log(request_line, code="200 -"))
    assert record["operation"] == operation
    assert record["http_status"] == 200
    assert record["error_code"] is None
    assert (record["prefix"], record["delimiter"], record["max_keys"]) == (
        prefix,
        delimiter,
        max_keys,
    )


def test_head_bucket_and_non_listing_records():
    line = access_log('"HEAD / HTTP/1.1"', operation="REST.HEAD.BUCKET")
    assert read_record(line)["operation"] == "HeadBucket"
    assert read_record(line)["prefix"] is None
    line = access_log('"GET /path HTTP/1.1"', operation="REST.GET.OBJECT", key="path")
    assert read_record(line) is None
    assert read_record('invalid log from "secret"') is None


def test_unescaped_quotes_and_unknown_duplicate_fields_are_redacted():
    line = access_log(
        '"GET /?prefix=landing/customer"secret&max-keys=1&max-keys=2'
        '&delimiter=bad-secret&X-Amz-Security-Token=pass-secret HTTP/1.1"'
    )
    record = read_record(line)
    assert record["prefix"] == "[redacted]"
    assert record["delimiter"] == "[redacted]"
    assert record["max_keys"] == "[redacted]"
    assert "secret" not in json.dumps(record)


def test_local_cli_only_emits_matching_sanitized_records(tmp_path, capsys):
    log = tmp_path / "access.log"
    log.write_text(
        access_log('"GET /?prefix=%2F HTTP/1.1"')
        + "\n"
        + access_log('"GET / HTTP/1.1"', request_id="OTHERID123456789")
        + "\n",
        encoding="utf-8",
    )
    assert main(["--request-id", REQUEST_ID, str(log)]) == 0
    stdout, stderr = capsys.readouterr()
    assert json.loads(stdout)["request_id"] == REQUEST_ID
    assert "sentinel" not in stdout and stderr == ""
    assert main(["--request-id", "ZZZZZZZZ12345678", str(log)]) == 1
    assert capsys.readouterr().out == ""
    assert main([str(tmp_path / "sensitive-path")]) == 2
    assert capsys.readouterr().err == "Unable to read a local S3 access log\n"


def test_spark_exceptions_expose_only_the_correlatable_request_id():
    message = (
        f"denied (Service: Amazon S3; Status Code: 403; Request ID: {REQUEST_ID}; "
        "S3 Extended Request ID: sentinel)"
    )
    assert S3_REQUEST_ID.search(message)[1] == REQUEST_ID
    assert (
        S3_REQUEST_ID.search(f"Service: S3, Request ID: {REQUEST_ID})")[1] == REQUEST_ID
    )
    assert S3_REQUEST_ID.search(f"request_id={REQUEST_ID}") is None
