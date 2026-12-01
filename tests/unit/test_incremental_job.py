"""Unit tests for incremental Bronze writing and orchestration."""

from unittest.mock import Mock, patch

import pytest

from pipelines.bronze.incremental_job import (
    parse_args,
    publish_manifest,
    verify_published,
)
from pipelines.bronze.incremental_reader import LandingReference
from pipelines.bronze.incremental_writer import (
    output_prefix,
    parquet_inventory,
    write_batch,
    write_table,
)
from pipelines.ingestion.incremental_source import (
    canonical_json,
    digest,
)

BUCKET = "ceiba-test-lakehouse"
OWNER = "123456789012"
TOKEN = "a" * 32
BATCH = "lote_01"

PREFIX = f"bronze/incremental/lote=01/runs/{TOKEN}/fuente=cliente/"

KEY = PREFIX + "part-00000.parquet"


@pytest.fixture
def s3():
    client = Mock()

    paginator = client.get_paginator.return_value

    paginator.paginate.return_value = [
        {
            "Contents": [
                {
                    "Key": KEY,
                    "Size": 100,
                    "ETag": '"test-etag"',
                },
                {
                    "Key": PREFIX + "_SUCCESS",
                    "Size": 0,
                },
            ]
        }
    ]

    client.head_object.return_value = {
        "VersionId": "version-01",
        "ContentLength": 100,
        "ETag": '"test-etag"',
        "ServerSideEncryption": "AES256",
    }

    client.list_objects_v2.return_value = {}

    return client


@pytest.fixture
def reference():
    return LandingReference(
        bucket=BUCKET,
        batch_id=BATCH,
        manifest_key=("artifacts/manifests/incremental/lote=01/_published.json"),
        manifest_version_id="landing-version",
        manifest_sha256="b" * 64,
    )


def test_output_prefix():
    assert output_prefix(BATCH, TOKEN, "cliente") == PREFIX


def test_reject_reserved_batch():
    with pytest.raises(ValueError):
        output_prefix("lote_03", TOKEN, "cliente")


def test_reject_invalid_table():
    with pytest.raises(ValueError):
        output_prefix(BATCH, TOKEN, "../invalid")


def test_reject_invalid_token():
    with pytest.raises(ValueError):
        output_prefix(BATCH, "../invalid", "cliente")


def test_parquet_inventory(s3):
    result = parquet_inventory(s3, BUCKET, OWNER, PREFIX)

    assert result == [
        {
            "key": KEY,
            "version_id": "version-01",
            "size_bytes": 100,
            "etag": '"test-etag"',
        }
    ]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("VersionId", "null"),
        ("ContentLength", 0),
        ("ContentLength", 200),
        ("ServerSideEncryption", "aws:kms"),
        ("ETag", '"different-etag"'),
    ],
)
def test_reject_invalid_parquet_metadata(s3, field, value):
    s3.head_object.return_value[field] = value

    with pytest.raises(ValueError):
        parquet_inventory(s3, BUCKET, OWNER, PREFIX)


def test_reject_empty_inventory(s3):
    paginator = s3.get_paginator.return_value
    paginator.paginate.return_value = [{}]

    with pytest.raises(ValueError, match="No Parquet"):
        parquet_inventory(s3, BUCKET, OWNER, PREFIX)


def test_reject_existing_output(s3):
    s3.list_objects_v2.return_value = {"Contents": [{"Key": KEY}]}

    with pytest.raises(ValueError, match="already exists"):
        write_table(
            Mock(),
            s3,
            BUCKET,
            OWNER,
            BATCH,
            TOKEN,
            "cliente",
            Mock(),
            1,
        )


def test_reject_wrong_input_count(s3):
    dataframe = Mock()
    data = dataframe.cache.return_value
    data.count.return_value = 2

    with pytest.raises(ValueError, match="input count"):
        write_table(
            Mock(),
            s3,
            BUCKET,
            OWNER,
            BATCH,
            TOKEN,
            "cliente",
            dataframe,
            1,
        )

    data.write.mode.assert_not_called()
    data.unpersist.assert_called_once()


def test_reject_incomplete_batch(s3):
    with pytest.raises(ValueError, match="table inventory"):
        write_batch(
            Mock(),
            s3,
            BUCKET,
            OWNER,
            BATCH,
            TOKEN,
            {},
            {},
            Mock(),
        )


def test_write_verified_table(s3):
    spark = Mock()
    dataframe = Mock()
    data = dataframe.cache.return_value
    written = spark.read.parquet.return_value

    data.count.return_value = 1
    written.count.return_value = 1

    data.schema.simpleString.return_value = "struct<id:string>"
    written.schema.simpleString.return_value = "struct<id:string>"
    written.schema.jsonValue.return_value = {"type": "struct"}

    data.exceptAll.return_value.limit.return_value.count.return_value = 0
    written.exceptAll.return_value.limit.return_value.count.return_value = 0

    result = write_table(
        spark,
        s3,
        BUCKET,
        OWNER,
        BATCH,
        TOKEN,
        "cliente",
        dataframe,
        1,
    )

    assert result["rows"] == 1
    assert result["table"] == "cliente"
    assert result["parquet_uri"] == f"s3://{BUCKET}/{PREFIX}"

    data.write.mode.assert_called_once_with("errorifexists")
    data.unpersist.assert_called_once()


def test_publish_manifest(s3):
    manifest = {"batch_id": BATCH, "status": "PUBLISHED"}
    key = PREFIX.removesuffix("fuente=cliente/") + "_published.json"

    s3.put_object.return_value = {"VersionId": "manifest-version"}

    with patch("pipelines.bronze.incremental_job.read_versioned_object") as verify:
        result = publish_manifest(s3, BUCKET, OWNER, key, manifest)

    assert result["manifest_key"] == key
    assert result["manifest_version_id"] == "manifest-version"
    assert result["manifest_sha256"] == digest(canonical_json(manifest))

    verify.assert_called_once()


def test_reject_unversioned_manifest(s3):
    s3.put_object.return_value = {"VersionId": "null"}

    with pytest.raises(ValueError):
        publish_manifest(
            s3,
            BUCKET,
            OWNER,
            PREFIX.removesuffix("fuente=cliente/") + "_published.json",
            {"batch_id": BATCH},
        )


def test_verify_existing_publication(s3, reference):
    objects = parquet_inventory(s3, BUCKET, OWNER, PREFIX)

    manifest = {
        "batch_id": BATCH,
        "batch_sha256": "c" * 64,
        "schema_version": "1.0.0",
        "execution_id": TOKEN,
        "total_rows": 1,
        "landing_manifest_key": reference.manifest_key,
        "landing_manifest_version_id": reference.manifest_version_id,
        "landing_manifest_sha256": reference.manifest_sha256,
        "stage": "bronze",
        "status": "PUBLISHED",
        "tables": [
            {
                "table": "cliente",
                "rows": 1,
                "parquet_uri": f"s3://{BUCKET}/{PREFIX}",
                "objects": objects,
            }
        ],
    }

    item = {
        "batch_sha256": "c" * 64,
        "manifest_key": PREFIX.removesuffix("fuente=cliente/") + "_published.json",
        "manifest_version_id": "manifest-version",
        "manifest_sha256": digest(canonical_json(manifest)),
    }

    with patch(
        "pipelines.bronze.incremental_job.read_versioned_object",
        return_value=canonical_json(manifest),
    ):
        result = verify_published(
            s3,
            reference,
            OWNER,
            item,
            {"cliente": 1},
        )

    assert result["status"] == "ALREADY_PUBLISHED"
    assert result["rows"] == 1

    s3.put_object.assert_not_called()


def test_parse_glue_arguments(reference):
    args = parse_args(
        [
            "--bucket",
            BUCKET,
            "--batch-id",
            BATCH,
            "--manifest-key",
            reference.manifest_key,
            "--manifest-version-id",
            reference.manifest_version_id,
            "--manifest-sha256",
            reference.manifest_sha256,
            "--control-table",
            "ceiba-test-batches",
            "--etl-control-table",
            "ceiba-test-etl-batches",
            "--JOB_NAME",
            "ceiba-bronze-incremental",
        ]
    )

    assert args.bucket == BUCKET
    assert args.batch_id == BATCH
    assert args.control_table == "ceiba-test-batches"
    assert args.etl_control_table == "ceiba-test-etl-batches"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("schema_version", "2.0.0"),
        ("batch_id", "lote_02"),
        ("batch_sha256", "d" * 64),
        ("landing_manifest_key", "incorrect.json"),
        ("landing_manifest_version_id", "incorrect-version"),
        ("landing_manifest_sha256", "d" * 64),
        ("execution_id", "b" * 32),
        ("execution_id", "../invalid"),
        ("stage", "landing"),
        ("status", "IN_PROGRESS"),
        ("total_rows", 999),
    ],
)
def test_reject_invalid_publication(s3, reference, field, value):
    manifest = {
        "schema_version": "1.0.0",
        "batch_id": BATCH,
        "batch_sha256": "c" * 64,
        "landing_manifest_key": reference.manifest_key,
        "landing_manifest_version_id": reference.manifest_version_id,
        "landing_manifest_sha256": reference.manifest_sha256,
        "execution_id": TOKEN,
        "stage": "bronze",
        "status": "PUBLISHED",
        "total_rows": 1,
        "tables": [
            {
                "table": "cliente",
                "rows": 1,
                "parquet_uri": f"s3://{BUCKET}/{PREFIX}",
                "objects": parquet_inventory(s3, BUCKET, OWNER, PREFIX),
            }
        ],
    }

    manifest[field] = value
    body = canonical_json(manifest)

    item = {
        "batch_sha256": "c" * 64,
        "manifest_key": (PREFIX.removesuffix("fuente=cliente/") + "_published.json"),
        "manifest_version_id": "manifest-version",
        "manifest_sha256": digest(body),
    }

    with (
        patch(
            "pipelines.bronze.incremental_job.read_versioned_object",
            return_value=body,
        ),
        pytest.raises(ValueError),
    ):
        verify_published(
            s3,
            reference,
            OWNER,
            item,
            {"cliente": 1},
        )

    s3.put_object.assert_not_called()


@pytest.mark.parametrize(
    "etl_name",
    [None, "ceiba-test-batches"],
)
def test_reject_invalid_control_arguments(reference, etl_name):
    argv = [
        "--bucket",
        BUCKET,
        "--batch-id",
        BATCH,
        "--manifest-key",
        reference.manifest_key,
        "--manifest-version-id",
        reference.manifest_version_id,
        "--manifest-sha256",
        reference.manifest_sha256,
        "--control-table",
        "ceiba-test-batches",
    ]

    if etl_name is not None:
        argv.extend(["--etl-control-table", etl_name])

    with pytest.raises(SystemExit) as error:
        parse_args(argv)

    assert error.value.code == 2


@pytest.mark.parametrize(
    "alteration",
    [None, "content", "version"],
)
def test_manifest_integrity_roundtrip(s3, reference, alteration):
    from io import BytesIO

    from pipelines.bronze.incremental_reader import read_versioned_object

    manifest = {
        "schema_version": "1.0.0",
        "batch_id": BATCH,
        "batch_sha256": "c" * 64,
        "landing_manifest_key": reference.manifest_key,
        "landing_manifest_version_id": reference.manifest_version_id,
        "landing_manifest_sha256": reference.manifest_sha256,
        "execution_id": TOKEN,
        "stage": "bronze",
        "status": "PUBLISHED",
        "total_rows": 1,
        "tables": [
            {
                "table": "cliente",
                "rows": 1,
                "parquet_uri": f"s3://{BUCKET}/{PREFIX}",
                "objects": parquet_inventory(s3, BUCKET, OWNER, PREFIX),
            }
        ],
    }

    key = PREFIX.removesuffix("fuente=cliente/") + "_published.json"
    stored = {}

    def put_object(**kwargs):
        stored["body"] = kwargs["Body"]
        return {"VersionId": "bronze-version-01"}

    def get_object(**kwargs):
        assert kwargs["Bucket"] == BUCKET
        assert kwargs["Key"] == key
        assert kwargs["ExpectedBucketOwner"] == OWNER
        assert kwargs["VersionId"] == "bronze-version-01"

        return {
            "Body": BytesIO(stored["body"]),
            "VersionId": stored.get("version", "bronze-version-01"),
            "ContentLength": len(stored["body"]),
            "ServerSideEncryption": "AES256",
        }

    s3.put_object.side_effect = put_object
    s3.get_object.side_effect = get_object

    metadata = publish_manifest(s3, BUCKET, OWNER, key, manifest)

    assert metadata["manifest_sha256"] == digest(canonical_json(manifest))

    assert metadata["manifest_version_id"] == "bronze-version-01"

    verified = read_versioned_object(
        s3,
        bucket=BUCKET,
        owner=OWNER,
        key=key,
        version_id=metadata["manifest_version_id"],
        sha256=metadata["manifest_sha256"],
        max_bytes=1024 * 1024,
    )

    assert verified == canonical_json(manifest)

    item = {
        **metadata,
        "batch_sha256": manifest["batch_sha256"],
    }

    if alteration == "content":
        stored["body"] = stored["body"].replace(
            b'"total_rows":1',
            b'"total_rows":9',
        )

    if alteration == "version":
        stored["version"] = "unexpected-version"

    s3.put_object.reset_mock()

    if alteration is None:
        result = verify_published(s3, reference, OWNER, item, {"cliente": 1})

        assert result["status"] == "ALREADY_PUBLISHED"
        assert result["rows"] == 1
    else:
        with pytest.raises(ValueError):
            verify_published(s3, reference, OWNER, item, {"cliente": 1})

    s3.put_object.assert_not_called()
