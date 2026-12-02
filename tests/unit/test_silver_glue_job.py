"""Offline tests for Silver job preparation."""

from unittest.mock import Mock, patch

import pytest

from pipelines.silver.glue_job import prepare_execution


@pytest.fixture
def arguments():
    return {
        "JOB_NAME": "ceiba-silver",
        "bucket": "ceiba-test-bucket",
        "bucket_owner": "123456789012",
        "execution_id": "a" * 32,
        "etl_control_table": "ceiba-etl",
        "input_manifest_key": ("manifests/silver-input/test.json"),
        "input_manifest_version_id": "test-version",
        "input_manifest_sha256": "b" * 64,
        "artifact_revision": "c" * 40,
    }


def test_prepare_execution(arguments):
    resolver = Mock(return_value=arguments)
    s3 = Mock()

    expected = {
        "bronze_manifests": {
            "historical": {},
            "01": {},
            "02": {},
        }
    }

    with patch(
        "pipelines.silver.glue_job.load_silver_inputs",
        return_value=expected,
    ) as loader:
        config, inputs = prepare_execution(
            ["glue_job.py"],
            s3,
            resolver=resolver,
        )

    assert config.stage == "silver"
    assert inputs == expected

    loader.assert_called_once_with(s3, config)


def test_invalid_runtime_blocks_input_read(arguments):
    arguments["execution_id"] = "../invalid"

    resolver = Mock(return_value=arguments)

    with patch("pipelines.silver.glue_job.load_silver_inputs") as loader:
        with pytest.raises(ValueError):
            prepare_execution(
                ["glue_job.py"],
                Mock(),
                resolver=resolver,
            )

    loader.assert_not_called()


def test_manifest_failure_blocks_execution(arguments):
    resolver = Mock(return_value=arguments)

    with patch(
        "pipelines.silver.glue_job.load_silver_inputs",
        side_effect=ValueError("Manifest SHA-256 mismatch"),
    ):
        with pytest.raises(
            ValueError,
            match="SHA-256",
        ):
            prepare_execution(
                ["glue_job.py"],
                Mock(),
                resolver=resolver,
            )
