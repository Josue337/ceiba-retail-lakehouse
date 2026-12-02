"""Offline tests for shared Glue runtime components."""

import hashlib
import io
from unittest.mock import Mock

import pytest

from pipelines.common.glue_runtime import parse_runtime
from pipelines.common.manifest import read_input_manifest


@pytest.fixture
def arguments():
    return {
        "JOB_NAME": "ceiba-silver-test",
        "bucket": "ceiba-test-bucket",
        "bucket-owner": "123456789012",
        "execution-id": "a" * 32,
        "etl-control-table": "ceiba-etl-test",
        "input-manifest-key": ("manifests/silver-input/test.json"),
        "input-manifest-version-id": "test-version",
        "input-manifest-sha256": "b" * 64,
        "artifact-revision": "c" * 40,
    }


def test_silver_runtime(arguments):
    config = parse_runtime("silver", arguments)

    assert config.output_prefix == ("silver/runs/execution_id=" + "a" * 32 + "/")


def test_gold_runtime(arguments):
    arguments["input-manifest-key"] = (
        "silver/runs/execution_id=" + "a" * 32 + "/manifest.json"
    )

    config = parse_runtime("gold", arguments)

    assert config.output_prefix.startswith("gold/runs/")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("bucket-owner", "123"),
        ("execution-id", "../invalid"),
        ("input-manifest-sha256", "invalid"),
        ("artifact-revision", "invalid"),
        ("input-manifest-version-id", "null"),
        ("input-manifest-key", "bronze/test.json"),
        (
            "input-manifest-key",
            "manifests/silver-input/../test.json",
        ),
        ("JOB_NAME", ""),
    ],
)
def test_invalid_arguments(arguments, field, value):
    arguments[field] = value

    with pytest.raises(ValueError):
        parse_runtime("silver", arguments)


def make_manifest_case(arguments, raw):
    arguments["input-manifest-sha256"] = hashlib.sha256(raw).hexdigest()

    config = parse_runtime("silver", arguments)

    s3 = Mock()

    s3.get_object.return_value = {
        "Body": io.BytesIO(raw),
        "ContentLength": len(raw),
        "VersionId": config.manifest_version_id,
    }

    return s3, config


def test_verified_manifest(arguments):
    raw = b'{"stage":"bronze"}'

    s3, config = make_manifest_case(arguments, raw)

    assert read_input_manifest(s3, config) == {"stage": "bronze"}

    s3.get_object.assert_called_once_with(
        Bucket=config.bucket,
        Key=config.manifest_key,
        VersionId=config.manifest_version_id,
        ExpectedBucketOwner=config.bucket_owner,
    )


def test_manifest_wrong_hash(arguments):
    s3, config = make_manifest_case(
        arguments,
        b'{"stage":"bronze"}',
    )

    s3.get_object.return_value["Body"] = io.BytesIO(b'{"stage":"silver"}')

    with pytest.raises(ValueError, match="SHA-256"):
        read_input_manifest(s3, config)


def test_manifest_wrong_version(arguments):
    s3, config = make_manifest_case(
        arguments,
        b'{"stage":"bronze"}',
    )

    s3.get_object.return_value["VersionId"] = "wrong"

    with pytest.raises(ValueError, match="version"):
        read_input_manifest(s3, config)


@pytest.mark.parametrize(
    "raw",
    [
        b'{"stage":"bronze","stage":"silver"}',
        b'["bronze"]',
        b'{"value":NaN}',
    ],
)
def test_invalid_manifest_json(arguments, raw):
    s3, config = make_manifest_case(arguments, raw)

    with pytest.raises(ValueError):
        read_input_manifest(s3, config)
