"""Exercise serialized and signed requests using a synthetic HTTP transport."""

import hashlib
import hmac
import re
from base64 import b64encode
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from urllib.parse import urlsplit

import boto3
import pytest
from botocore.awsrequest import AWSResponse
from botocore.exceptions import ClientError, ParamValidationError

from pipelines.common.s3_create_only import create_s3_client, put_create_only

ARGS = {
    "Bucket": "audit-placeholder",
    "Key": "silver/_published.json",
    "Body": b'{"synthetic":true}',
    "ExpectedBucketOwner": "000000000000",
    "ServerSideEncryption": "AES256",
    "ContentType": "application/json",
}


class Raw(BytesIO):
    def stream(self, amt=None, **kwargs):
        yield self.read(amt or -1)


@pytest.fixture
def transport(monkeypatch, request):
    monkeypatch.setenv("AWS_MAX_ATTEMPTS", str(getattr(request, "param", 1)))
    client = create_s3_client(
        boto3.Session(region_name="us-east-2"),
        endpoint_url="https://s3.invalid",
        aws_access_key_id="synthetic",
        aws_secret_access_key="synthetic",
    )
    requests = []
    replies = []

    def send(request):
        headers = {
            key.lower(): value.decode() if isinstance(value, bytes) else value
            for key, value in request.headers.items()
        }
        body = request.body.read() if hasattr(request.body, "read") else request.body
        requests.append((request.method, request.url, body, headers))
        status, code = replies.pop(0) if replies else (200, "")
        body = f"<Error><Code>{code}</Code></Error>".encode() if code else b""
        return AWSResponse(
            request.url,
            status,
            {"content-length": str(len(body)), "x-amz-version-id": "v1"},
            Raw(body),
        )

    monkeypatch.setattr(client._endpoint.http_session, "send", send)
    monkeypatch.setattr("pipelines.common.s3_create_only.time.sleep", lambda _: None)
    return client, requests, replies


def check_signed(method, url, body, headers):
    assert method == "PUT"
    assert url.endswith("/audit-placeholder/silver/_published.json")
    assert body == ARGS["Body"]
    assert headers["if-none-match"] == "*"
    assert (
        headers["x-amz-checksum-sha256"]
        == b64encode(hashlib.sha256(body).digest()).decode()
    )
    assert headers["content-type"] == "application/json"
    assert headers["x-amz-expected-bucket-owner"] == "000000000000"
    assert headers["x-amz-server-side-encryption"] == "AES256"
    authorization = headers["authorization"]
    assert authorization.startswith("AWS4-HMAC-SHA256 ")
    signed = re.search(r"SignedHeaders=([^, ]+)", authorization)[1].split(";")
    assert {
        "if-none-match",
        "x-amz-checksum-sha256",
        "x-amz-expected-bucket-owner",
        "x-amz-server-side-encryption",
    } <= set(signed)

    # Reconstruct the signature for this fixed path and empty query string.
    location = urlsplit(url)
    canonical_headers = dict(headers, host=location.netloc)
    fields = "".join(f"{name}:{canonical_headers[name]}\n" for name in signed)
    canonical = "\n".join(
        (
            method,
            location.path,
            location.query,
            fields,
            ";".join(signed),
            headers["x-amz-content-sha256"],
        )
    )
    date = headers["x-amz-date"]
    scope = f"{date[:8]}/us-east-2/s3/aws4_request"
    to_sign = "\n".join(
        (
            "AWS4-HMAC-SHA256",
            date,
            scope,
            hashlib.sha256(canonical.encode()).hexdigest(),
        )
    )
    key = b"AWS4synthetic"
    for part in scope.split("/"):
        key = hmac.digest(key, part.encode(), "sha256")
    assert authorization.endswith(
        "Signature=" + hmac.digest(key, to_sign.encode(), "sha256").hex()
    )


def test_signed_condition_and_unconditional_isolation(transport):
    client, requests, _ = transport
    assert put_create_only(client, **ARGS)["VersionId"] == "v1"
    check_signed(*requests[0])
    client.put_object(**ARGS)
    headers = requests[1][3]
    assert "if-none-match" not in headers
    assert "x-amz-checksum-sha256" not in headers
    assert headers["x-amz-server-side-encryption"] == "AES256"


def test_sdk_model_without_compatibility(transport):
    client, requests, _ = transport
    # Unregistering is confined to this test client.
    client.meta.events.unregister(
        "before-parameter-build.s3.PutObject", unique_id="ceiba-create-only-extract"
    )
    members = client.meta.service_model.operation_model("PutObject").input_shape.members
    if "IfNoneMatch" in members:
        put_create_only(client, **ARGS)
        check_signed(*requests[0])
    else:
        with pytest.raises(ParamValidationError, match="IfNoneMatch"):
            put_create_only(client, **ARGS)
        assert requests == []


@pytest.mark.parametrize(
    ("replies", "expected", "count"),
    [
        ([(409, "ConditionalRequestConflict")], None, 2),
        ([(409, ""), (412, "PreconditionFailed")], "PreconditionFailed", 2),
        ([(409, "ConditionalRequestConflict")] * 3, "ConditionalRequestConflict", 3),
        ([(409, "OperationAborted")], "OperationAborted", 1),
        ([(412, "PreconditionFailed")], "PreconditionFailed", 1),
        ([(403, "AccessDenied")], "AccessDenied", 1),
        ([(400, "BadDigest")], "BadDigest", 1),
    ],
)
def test_response_and_retry(transport, replies, expected, count):
    client, requests, scripted = transport
    scripted.extend(replies)
    if expected:
        with pytest.raises(ClientError) as raised:
            put_create_only(client, **ARGS)
        assert raised.value.response["Error"]["Code"] == expected
    else:
        assert put_create_only(client, **ARGS)["VersionId"] == "v1"
    assert len(requests) == count
    for request in requests:
        check_signed(*request)


def test_parallel_mixed_requests(transport):
    client, requests, _ = transport

    def send(index):
        args = dict(ARGS, Key=f"test/{index}")
        operation = (
            put_create_only if index % 2 else lambda s3, **kw: s3.put_object(**kw)
        )
        return operation(client, **args)["VersionId"]

    with ThreadPoolExecutor(4) as executor:
        assert list(executor.map(send, range(24))) == ["v1"] * 24
    assert len(requests) == 24
    for _, url, _, headers in requests:
        conditional = bool(int(url.rsplit("/", 1)[1]) % 2)
        assert ("if-none-match" in headers) == conditional
        assert ("x-amz-checksum-sha256" in headers) == conditional


def test_rejects_stream(transport):
    client, requests, _ = transport
    with pytest.raises(TypeError, match="require bytes"):
        put_create_only(client, **dict(ARGS, Body=BytesIO(b"test")))
    assert requests == []


@pytest.mark.parametrize("transport", [2], indirect=True)
def test_botocore_retry_replays_signed_request(transport):
    client, requests, replies = transport
    replies.append((500, "InternalError"))
    assert put_create_only(client, **ARGS)["VersionId"] == "v1"
    assert len(requests) == 2
    for request in requests:
        check_signed(*request)


def test_handlers_registered_once_and_only_for_legacy(transport):
    client, _, _ = transport
    members = client.meta.service_model.operation_model("PutObject").input_shape.members
    emitter = client.meta.events._emitter
    for index in range(3):
        put_create_only(client, **dict(ARGS, Key=f"event-test/{index}"))
    for event, handler, name in (
        ("before-parameter-build", "_extract_condition", "extract"),
        ("before-call", "_restore_condition", "restore"),
    ):
        registered = emitter._unique_id_handlers.get(f"ceiba-create-only-{name}")
        callbacks = emitter._handlers.prefix_search(f"{event}.s3.PutObject")
        hits = sum(
            callback.__name__ == handler
            for callback in callbacks
            if hasattr(callback, "__name__")
        )
        if "IfNoneMatch" in members:
            assert registered is None
            assert hits == 0
        else:
            assert registered["handler"].__name__ == handler
            assert hits == 1
