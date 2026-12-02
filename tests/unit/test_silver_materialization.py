"""Tests for versioned Bronze materialization."""

from copy import deepcopy
from unittest.mock import Mock

import pytest

from pipelines.silver import materialization as m

BUCKET = "ceiba-test-bucket"
OWNER = "123456789012"
EXECUTION = "a" * 32


@pytest.fixture
def environment(monkeypatch):
    source = {
        "key": (
            "bronze/incremental/lote=01/runs/"
            + "b" * 32
            + "/fuente=cliente/part-00000.parquet"
        ),
        "version_id": "source-v1",
        "size_bytes": 1024,
        "etag": '"source-etag"',
    }

    publication = {
        "control": {
            "manifest_key": "bronze/_published.json",
            "manifest_version_id": "manifest-v1",
            "manifest_sha256": "c" * 64,
        },
        "manifest": {
            "total_rows": 2628,
            "tables": [
                {
                    "table": "cliente",
                    "rows": 2628,
                    "schema": {
                        "type": "struct",
                        "fields": [],
                    },
                    "objects": [source],
                }
            ],
        },
    }

    reader = Mock(return_value=publication)

    monkeypatch.setattr(m, "read_bronze_publication", reader)

    s3 = Mock()
    control = Mock()
    staged = {}

    def copy_object(**kwargs):
        key = kwargs["Key"]

        staged[key] = {
            "VersionId": "destination-v1",
            "ContentLength": source["size_bytes"],
            "ETag": '"destination-etag"',
            "ServerSideEncryption": "AES256",
        }

        return {
            "CopySourceVersionId": source["version_id"],
            "VersionId": "destination-v1",
            "CopyObjectResult": {
                "ETag": '"destination-etag"',
            },
        }

    def head_object(**kwargs):
        return deepcopy(staged[kwargs["Key"]])

    def list_objects(**kwargs):
        contents = [
            {
                "Key": key,
                "Size": entry["ContentLength"],
                "ETag": entry["ETag"],
            }
            for key, entry in staged.items()
            if key.startswith(kwargs["Prefix"])
        ]

        return {
            "KeyCount": len(contents),
            "Contents": contents,
        }

    s3.copy_object.side_effect = copy_object
    s3.head_object.side_effect = head_object
    s3.list_objects_v2.side_effect = list_objects

    s3.get_paginator.return_value.paginate.side_effect = lambda **kwargs: [
        list_objects(**kwargs)
    ]

    return {
        "s3": s3,
        "control": control,
        "reader": reader,
        "source": source,
        "staged": staged,
        "publication": publication,
    }


def run(env, execution=EXECUTION, batch="lote_01"):
    return m.materialize_batch(
        env["s3"],
        env["control"],
        batch,
        BUCKET,
        OWNER,
        execution_id=execution,
    )


def test_exact_source_version(environment):
    env = environment
    result = run(env)
    source = env["source"]

    destination = (
        f"silver/_staging/execution_id={EXECUTION}/"
        "lote=01/fuente=cliente/part-00000000.parquet"
    )

    env["s3"].copy_object.assert_called_once_with(
        Bucket=BUCKET,
        Key=destination,
        CopySource={
            "Bucket": BUCKET,
            "Key": source["key"],
            "VersionId": source["version_id"],
        },
        CopySourceIfMatch=source["etag"],
        ExpectedBucketOwner=OWNER,
        ExpectedSourceBucketOwner=OWNER,
        ServerSideEncryption="AES256",
        MetadataDirective="COPY",
    )

    assert result["total_rows"] == 2628
    assert result["total_bytes"] == 1024

    entry = result["tables"][0]["objects"][0]

    assert entry["key"] == destination
    assert entry["source_version_id"] == "source-v1"
    assert entry["version_id"] == "destination-v1"


def test_preserve_manifest_identity(environment):
    result = run(environment)

    assert result["source_manifest_key"] == ("bronze/_published.json")

    assert result["source_manifest_version_id"] == ("manifest-v1")

    assert result["source_manifest_sha256"] == "c" * 64


def test_no_driver_download(environment):
    run(environment)

    environment["s3"].get_object.assert_not_called()


def test_execution_isolation(environment):
    first = run(environment, execution="a" * 32)
    second = run(environment, execution="d" * 32)

    assert first["prefix"] != second["prefix"]
    assert len(environment["staged"]) == 2


def test_generated_execution_identity(environment):
    first = run(environment, execution=None)
    second = run(environment, execution=None)

    assert len(first["execution_id"]) == 32
    assert first["execution_id"] != second["execution_id"]


def test_reject_existing_execution(environment):
    run(environment)

    with pytest.raises(ValueError, match="already exists"):
        run(environment)

    assert environment["s3"].copy_object.call_count == 1


@pytest.mark.parametrize(
    "execution",
    ["", "invalid", "../escape", "A" * 32, 123],
)
def test_reject_invalid_execution(environment, execution):
    with pytest.raises(ValueError, match="execution"):
        run(environment, execution=execution)

    environment["reader"].assert_not_called()
    environment["s3"].copy_object.assert_not_called()


def test_reject_reserved_batch(environment):
    with pytest.raises(ValueError):
        run(environment, batch="lote_03")

    environment["reader"].assert_not_called()
    environment["s3"].copy_object.assert_not_called()


def test_reject_unpublished_bronze(environment):
    environment["reader"].side_effect = ValueError("Bronze not published")

    with pytest.raises(ValueError, match="not published"):
        run(environment)

    environment["s3"].copy_object.assert_not_called()


@pytest.mark.parametrize(
    "size",
    [0, -1, True, m.MAX_COPY_BYTES + 1],
)
def test_reject_unsupported_size(environment, size):
    environment["source"]["size_bytes"] = size

    with pytest.raises(ValueError, match="copy size"):
        run(environment)

    environment["s3"].copy_object.assert_not_called()


def test_reject_wrong_source_version(environment):
    original = environment["s3"].copy_object.side_effect

    def wrong_version(**kwargs):
        result = original(**kwargs)
        result["CopySourceVersionId"] = "wrong-version"
        return result

    environment["s3"].copy_object.side_effect = wrong_version

    with pytest.raises(ValueError, match="source version"):
        run(environment)


def test_reject_missing_destination_version(environment):
    original = environment["s3"].copy_object.side_effect

    def missing_version(**kwargs):
        result = original(**kwargs)
        result.pop("VersionId")
        return result

    environment["s3"].copy_object.side_effect = missing_version

    with pytest.raises(ValueError):
        run(environment)


def test_reject_missing_destination_etag(environment):
    original = environment["s3"].copy_object.side_effect

    def missing_etag(**kwargs):
        result = original(**kwargs)
        result["CopyObjectResult"] = {}
        return result

    environment["s3"].copy_object.side_effect = missing_etag

    with pytest.raises(ValueError, match="ETag"):
        run(environment)


@pytest.mark.parametrize(
    "field,value",
    [
        ("VersionId", "wrong-version"),
        ("ContentLength", 999),
        ("ETag", '"wrong-etag"'),
        ("ServerSideEncryption", "aws:kms"),
    ],
)
def test_reject_invalid_staged_object(environment, field, value):
    original = environment["s3"].head_object.side_effect

    def invalid_head(**kwargs):
        result = original(**kwargs)
        result[field] = value
        return result

    environment["s3"].head_object.side_effect = invalid_head

    with pytest.raises(ValueError, match="object mismatch"):
        run(environment)


def test_detect_latest_version_change(environment):
    result = run(environment)

    original = environment["s3"].head_object.side_effect

    def changed_head(**kwargs):
        response = original(**kwargs)

        if "VersionId" not in kwargs:
            response["VersionId"] = "new-version"

        return response

    environment["s3"].head_object.side_effect = changed_head

    with pytest.raises(ValueError, match="object mismatch"):
        m.verify_staging(environment["s3"], BUCKET, OWNER, result)


def test_reject_incomplete_inventory(environment):
    result = run(environment)

    paginator = environment["s3"].get_paginator.return_value

    paginator.paginate.side_effect = None
    paginator.paginate.return_value = [{"Contents": []}]

    with pytest.raises(ValueError, match="inventory"):
        m.verify_staging(environment["s3"], BUCKET, OWNER, result)


def test_reject_extra_staged_object(environment):
    result = run(environment)

    environment["staged"][result["prefix"] + "unexpected.parquet"] = {
        "VersionId": "unexpected-v1",
        "ContentLength": 10,
        "ETag": '"unexpected"',
        "ServerSideEncryption": "AES256",
    }

    with pytest.raises(ValueError, match="inventory"):
        m.verify_staging(environment["s3"], BUCKET, OWNER, result)


def test_recovery_after_partial_copy(environment):
    env = environment

    second = deepcopy(env["source"])
    second["key"] = second["key"].replace("part-00000", "part-00001")

    env["publication"]["manifest"]["tables"][0]["objects"].append(second)

    original = env["s3"].copy_object.side_effect
    calls = 0

    def fail_second_copy(**kwargs):
        nonlocal calls
        calls += 1

        if calls == 2:
            raise RuntimeError("Simulated copy failure")

        return original(**kwargs)

    env["s3"].copy_object.side_effect = fail_second_copy

    with pytest.raises(RuntimeError, match="copy failure"):
        run(env)

    assert len(env["staged"]) == 1

    with pytest.raises(ValueError, match="already exists"):
        run(env)

    env["s3"].copy_object.side_effect = original

    recovered = run(env, execution="d" * 32)

    assert recovered["total_bytes"] == 2048
    assert len(recovered["tables"][0]["objects"]) == 2
    assert len(env["staged"]) == 3


def test_does_not_modify_bronze_control(environment):
    run(environment)

    control = environment["control"]

    control.put_item.assert_not_called()
    control.update_item.assert_not_called()
    control.delete_item.assert_not_called()

    environment["s3"].delete_object.assert_not_called()
