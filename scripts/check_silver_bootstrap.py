"""Inspect requests from the Glue 5.0 SDK without opening a network connection."""

import argparse
import ast
import base64
import hashlib
import hmac
import io
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, unquote, urlsplit
from zipfile import ZipFile

import boto3
import botocore
from botocore.awsrequest import AWSResponse
from botocore.config import Config
from botocore.exceptions import ClientError, ParamValidationError

from pipelines.common.glue_runtime import parse_runtime
from pipelines.common.versioned_output import put_manifest
from pipelines.silver import glue_job

BUCKET = "ceiba-verification-example"
OWNER = "123456789012"
KEY = f"silver/runs/execution_id={'a' * 32}/_published.json"
VERSION = "local-version"
ACCESS_KEY = "SILVERTESTACCESS"
SECRET = b"local-sigv4-test-secret"
TOKEN = "local-session-token"


def verify_model(client, library):
    """Check the Python S3 arguments in the Silver runtime against Glue's model."""
    methods = client.meta.method_to_api_mapping
    model = client.meta.service_model
    unsupported = []
    shared = {
        "pipelines/common/manifest.py",
        "pipelines/common/versioned_output.py",
        "pipelines/bronze/incremental_reader.py",
    }
    with ZipFile(library) as archive:
        for name in archive.namelist():
            if name not in shared and not name.startswith("pipelines/silver/"):
                continue
            for node in ast.walk(ast.parse(archive.read(name))):
                if not isinstance(node, ast.Call) or not isinstance(
                    node.func, ast.Attribute
                ):
                    continue
                caller = node.func.value
                if not isinstance(caller, ast.Name):
                    continue
                if caller.id == "paginator" and node.func.attr == "paginate":
                    method = "list_objects_v2"
                elif caller.id == "s3" and node.func.attr in methods:
                    method = node.func.attr
                else:
                    continue
                valid = model.operation_model(methods[method]).input_shape.members
                for keyword in node.keywords:
                    if keyword.arg is None:
                        assert (name, method, ast.unparse(keyword.value)) == (
                            "pipelines/silver/materialization.py",
                            "head_object",
                            "version_args",
                        )
                        args = {"VersionId"}
                    else:
                        args = {keyword.arg}
                    unsupported.extend(
                        (name, method, arg) for arg in args.difference(valid)
                    )
    assert unsupported == [
        ("pipelines/common/versioned_output.py", "put_object", "IfNoneMatch")
    ], unsupported
    print("Glue S3 input model: IfNoneMatch on PutObject is the only mismatch")


def verify_signature(request, url, headers):
    scheme, values = headers["authorization"].split(" ", 1)
    assert scheme == "AWS4-HMAC-SHA256"
    auth = dict(value.split("=", 1) for value in values.split(", "))
    access_key, scope = auth["Credential"].split("/", 1)
    date = headers["x-amz-date"]
    assert access_key == ACCESS_KEY
    assert scope == f"{date[:8]}/us-east-2/s3/aws4_request"
    signed = auth["SignedHeaders"].split(";")
    assert {
        "host",
        "if-none-match",
        "x-amz-checksum-sha256",
        "x-amz-expected-bucket-owner",
        "x-amz-security-token",
        "x-amz-server-side-encryption",
    } <= set(signed)
    headers.setdefault("host", url.netloc)
    canonical = "\n".join(
        (
            request.method,
            url.path,
            url.query,
            "".join(f"{name}:{headers[name]}\n" for name in signed),
            auth["SignedHeaders"],
            headers["x-amz-content-sha256"],
        )
    )
    to_sign = "\n".join(
        (scheme, date, scope, hashlib.sha256(canonical.encode()).hexdigest())
    )
    key = b"AWS4" + SECRET
    for component in scope.split("/"):
        key = hmac.digest(key, component.encode(), "sha256")
    assert auth["Signature"] == hmac.digest(key, to_sign.encode(), "sha256").hex()


class RawResponse(io.BytesIO):
    def stream(self, amt=None, decode_content=False):
        yield self.read()


class ObjectEndpoint:
    """Inspect the signed request and enforce create-only semantics in memory."""

    def __init__(self):
        self.payload = None
        self.methods = []
        self.creates = 0
        self.rejected = 0

    def send(self, request):
        self.methods.append(request.method)
        url = urlsplit(request.url)
        headers = {
            name.lower(): value.decode("ascii") if isinstance(value, bytes) else value
            for name, value in request.headers.items()
        }
        assert url.scheme == "https"
        assert url.netloc == f"{BUCKET}.s3.us-east-2.amazonaws.com"
        assert headers["x-amz-expected-bucket-owner"] == OWNER
        assert headers["x-amz-security-token"] == TOKEN
        response_headers = {
            "x-amz-version-id": VERSION,
            "x-amz-server-side-encryption": "AES256",
        }
        response = b""
        code = 200
        if request.method == "PUT":
            assert not url.query
            if url.path == "/ordinary-put":
                assert "if-none-match" not in headers
                assert "x-amz-checksum-sha256" not in headers
                return AWSResponse(request.url, 200, response_headers, RawResponse())
            assert unquote(url.path) == f"/{KEY}"
            body = request.body.read()
            assert headers["content-type"] == "application/json"
            assert headers["if-none-match"] == "*"
            assert headers["x-amz-server-side-encryption"] == "AES256"
            assert headers["x-amz-checksum-sha256"] == base64.b64encode(
                hashlib.sha256(body).digest()
            ).decode("ascii")
            verify_signature(request, url, headers)
            if self.payload is None:
                self.payload = body
                self.creates += 1
            else:
                self.rejected += 1
                code = 412
                response = b"<Error><Code>PreconditionFailed</Code></Error>"
        else:
            assert unquote(url.path) == f"/{KEY}"
            assert self.payload is not None
            if request.method == "GET":
                assert parse_qs(url.query) == {"versionId": [VERSION]}
                response = self.payload
            else:
                assert request.method == "HEAD"
                assert not url.query
        response_headers["content-length"] = str(len(response))
        return AWSResponse(request.url, code, response_headers, RawResponse(response))


def verify_requests():
    client = boto3.client(
        "s3",
        region_name="us-east-2",
        aws_access_key_id=ACCESS_KEY,
        aws_secret_access_key=SECRET.decode("ascii"),
        aws_session_token=TOKEN,
        config=Config(signature_version="s3v4"),
    )
    endpoint = ObjectEndpoint()
    first = b'{"object":"original"}'
    other = b'{"object":"different"}'
    config = parse_runtime(
        "silver",
        {
            "JOB_NAME": "silver",
            "bucket": BUCKET,
            "bucket-owner": OWNER,
            "execution-id": "a" * 32,
            "etl-control-table": "silver-control",
            "input-manifest-key": "manifests/silver-input/test.json",
            "input-manifest-version-id": VERSION,
            "input-manifest-sha256": "a" * 64,
            "artifact-revision": "b" * 40,
        },
    )
    with patch.object(client._endpoint.http_session, "send", endpoint.send):
        try:
            put_manifest(client, config, KEY, first)
        except ParamValidationError as error:
            assert "IfNoneMatch" in str(error)
        else:
            raise AssertionError("The unmodified Glue client accepted IfNoneMatch")
        assert endpoint.methods == []
        glue_job.configure_silver_s3(client)
        expected = {
            "manifest_key": KEY,
            "manifest_version_id": VERSION,
            "manifest_sha256": hashlib.sha256(first).hexdigest(),
        }
        assert put_manifest(client, config, KEY, first) == expected
        assert put_manifest(client, config, KEY, first) == expected
        try:
            put_manifest(client, config, KEY, other)
        except ValueError as error:
            assert str(error) == "Manifest SHA-256 mismatch"
        else:
            raise AssertionError("A different payload was accepted after HTTP 412")
        assert endpoint.methods == ["PUT", "HEAD", "GET"] * 3
        assert (endpoint.payload, endpoint.creates, endpoint.rejected) == (first, 1, 2)
        client.put_object(
            Bucket=BUCKET, Key="ordinary-put", Body=first, ExpectedBucketOwner=OWNER
        )
        denied = AWSResponse("https://example.invalid", 403, {}, RawResponse())
        with patch.object(client._endpoint.http_session, "send", return_value=denied):
            try:
                put_manifest(client, config, KEY, first)
            except ClientError as error:
                assert error.response["ResponseMetadata"]["HTTPStatusCode"] == 403
            else:
                raise AssertionError("A non-412 error was swallowed")
    print("Verified signed PUT, exact version reads, 412 replay/collision and 403")
    return client


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", required=True, type=Path)
    args = parser.parse_args()
    sdk = (boto3.__version__, botocore.__version__)
    assert sdk == ("1.34.131", "1.34.131"), sdk
    library = str(args.library.resolve())
    assert glue_job.__spec__.origin == f"{library}/pipelines/silver/glue_job.py"
    client = verify_requests()
    verify_model(client, args.library)


if __name__ == "__main__":
    main()
