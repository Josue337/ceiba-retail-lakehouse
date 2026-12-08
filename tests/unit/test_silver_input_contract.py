"""Offline tests for Silver input and Glue arguments."""

from unittest.mock import Mock

import pytest

from pipelines.common.glue_arguments import (
    GLUE_ARGUMENTS,
    resolve_runtime,
)
from pipelines.silver.input_contract import (
    validate_silver_input,
)


@pytest.fixture
def manifest():
    return {
        "schema_version": "1.0.0",
        "stage": "silver-input",
        "sources": {
            batch: {
                "manifest_key": (
                    "bronze/manifests/historical/test.json"
                    if batch == "historical"
                    else (
                        f"bronze/incremental/lote={batch}/runs/"
                        f"{'b' * 32}/_published.json"
                    )
                ),
                "manifest_version_id": "version-test",
                "manifest_sha256": "a" * 64,
            }
            for batch in ("historical", "01", "02")
        },
        "quarantine_authorization": {
            "key": ("manifests/authorizations/test.json"),
            "version_id": "version-test",
            "sha256": "b" * 64,
        },
    }


def test_valid_input(manifest):
    assert validate_silver_input(manifest) == manifest


def test_missing_batch(manifest):
    del manifest["sources"]["02"]

    with pytest.raises(ValueError, match="source batches"):
        validate_silver_input(manifest)


def test_unauthorized_batch(manifest):
    manifest["sources"]["03"] = manifest["sources"]["02"]

    with pytest.raises(ValueError, match="source batches"):
        validate_silver_input(manifest)


def test_repeated_reference(manifest):
    manifest["sources"]["02"] = manifest["sources"]["01"]

    with pytest.raises(ValueError, match="Repeated"):
        validate_silver_input(manifest)


def test_wrong_stage(manifest):
    manifest["stage"] = "gold"

    with pytest.raises(ValueError, match="stage"):
        validate_silver_input(manifest)


def test_wrong_schema_version(manifest):
    manifest["schema_version"] = "3.0.0"

    with pytest.raises(ValueError, match="version"):
        validate_silver_input(manifest)


def test_invalid_hash(manifest):
    manifest["sources"]["01"]["manifest_sha256"] = "bad"

    with pytest.raises(ValueError, match="SHA-256"):
        validate_silver_input(manifest)


def test_unversioned_reference(manifest):
    manifest["sources"]["02"]["manifest_version_id"] = "null"

    with pytest.raises(ValueError, match="version"):
        validate_silver_input(manifest)


def test_invalid_authorization_prefix(manifest):
    manifest["quarantine_authorization"]["key"] = "bronze/test.json"

    with pytest.raises(ValueError, match="reference key"):
        validate_silver_input(manifest)


def test_missing_authorization(manifest):
    del manifest["quarantine_authorization"]

    with pytest.raises(ValueError, match="input fields"):
        validate_silver_input(manifest)


def test_glue_argument_adapter():
    resolver = Mock(
        return_value={
            "JOB_NAME": "ceiba-silver",
            "bucket": "ceiba-test-bucket",
            "bucket_owner": "123456789012",
            "execution_id": "a" * 32,
            "etl_control_table": "ceiba-etl",
            "input_manifest_key": ("manifests/silver-input/test.json"),
            "input_manifest_version_id": "version-test",
            "input_manifest_sha256": "b" * 64,
            "artifact_revision": "c" * 40,
        }
    )

    argv = ["glue_job.py"]

    config = resolve_runtime(
        "silver",
        argv,
        resolver=resolver,
    )

    resolver.assert_called_once_with(
        argv,
        list(GLUE_ARGUMENTS),
    )

    assert config.stage == "silver"
    assert config.bucket_owner == "123456789012"
    assert config.execution_id == "a" * 32


def test_reject_other_batch_path_before_io(manifest):
    reference = manifest["sources"]["01"]
    reference["manifest_key"] = reference["manifest_key"].replace("lote=01", "lote=03")
    with pytest.raises(ValueError, match="incremental Bronze manifest key"):
        validate_silver_input(manifest)


def test_protected_inventory_key_checked_before_nested_reads(manifest, monkeypatch):
    from unittest.mock import Mock

    from pipelines.silver.input_loader import load_silver_inputs

    read = Mock(return_value=manifest)
    monkeypatch.setattr("pipelines.silver.input_loader.read_input_manifest", read)
    config = Mock(stage="silver")
    s3 = Mock()
    with pytest.raises(ValueError, match="protected Glue key"):
        load_silver_inputs(
            s3,
            config,
            historical_inventory_key="bronze/manifests/historical/other.json",
        )
    read.assert_called_once_with(s3, config)
