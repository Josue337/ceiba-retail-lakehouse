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


def test_persisted_approval_binds_attempt_and_generation(arguments):
    import hashlib
    import json
    from io import BytesIO

    from pipelines.common.publication_identity import build_identity
    from pipelines.silver.glue_job import resolve_invocation
    from pipelines.silver.invoker import verify_approval

    arguments.update(
        bronze_control_table="ceiba-bronze-control",
        historical_inventory_key="bronze/manifests/historical/test.json",
        approval_version_id="approved-v1",
        approval_sha256="d" * 64,
    )
    config, args = resolve_invocation(["silver.py"], Mock(return_value=arguments))
    identity = build_identity(config, expected_generation=0, expected_predecessor=None)
    approval = {
        "schema_version": "1.0.0",
        "stage": "silver-release-approval",
        "job_name": config.job_name,
        "execution_id": config.execution_id,
        "bronze_control_table": args["bronze_control_table"],
        "etl_control_table": config.control_table,
        "identity": identity,
        "expires_at": 200,
    }
    s3 = Mock()

    def proof():
        payload = json.dumps(approval).encode()
        args["approval_sha256"] = hashlib.sha256(payload).hexdigest()
        s3.get_object.return_value = {
            "VersionId": args["approval_version_id"],
            "ContentLength": len(payload),
            "Body": BytesIO(payload),
        }

    proof()
    assert (
        verify_approval(
            s3,
            config,
            args,
            config.artifact_revision,
            clock=lambda: 100,
        )
        == identity
    )
    s3.get_object.assert_called_once_with(
        Bucket=config.bucket,
        ExpectedBucketOwner=config.bucket_owner,
        Key=f"manifests/silver-approvals/{config.artifact_revision}/{config.execution_id}.json",
        VersionId="approved-v1",
    )

    proof()
    with pytest.raises(ValueError, match="expired"):
        verify_approval(s3, config, args, config.artifact_revision, clock=lambda: 200)

    approval["execution_id"] = "e" * 32
    proof()
    with pytest.raises(ValueError, match="does not match"):
        verify_approval(s3, config, args, config.artifact_revision, clock=lambda: 100)

    s3.reset_mock()
    with pytest.raises(ValueError, match="packaged revision"):
        verify_approval(s3, config, args, "f" * 40)
    s3.get_object.assert_not_called()


def test_blocks_nonempty_quarantine_before_running_glue(arguments):
    from pipelines.common.glue_arguments import resolve_runtime
    from pipelines.silver.glue_job import invoke

    config = resolve_runtime(
        "silver", ["silver.py"], resolver=Mock(return_value=arguments)
    )
    s3, dynamodb, control_client = Mock(), Mock(), Mock()
    with (
        patch("pipelines.silver.glue_job.verify_approval"),
        patch(
            "pipelines.silver.glue_job.load_silver_inputs",
            return_value={"quarantine_authorization": {"keys": [{}]}},
        ),
        patch("pipelines.silver.glue_job.execute") as execute,
        pytest.raises(ValueError, match="empty quarantine"),
    ):
        invoke(
            config,
            {"historical_inventory_key": "bronze/manifests/historical/test.json"},
            config.artifact_revision,
            s3,
            dynamodb,
            control_client,
        )
    execute.assert_not_called()
    dynamodb.Table.assert_not_called()


def test_rejects_duplicate_job_argument_before_resolving():
    from pipelines.silver.glue_job import resolve_invocation

    resolver = Mock()
    with pytest.raises(ValueError, match="Repeated Silver argument"):
        resolve_invocation(["silver.py", "--bucket=x", "--bucket", "y"], resolver)
    resolver.assert_not_called()


def test_invoker_hands_approved_inputs_to_runtime(arguments):
    from pipelines.common.glue_arguments import resolve_runtime
    from pipelines.common.publication_identity import build_identity
    from pipelines.silver.glue_job import invoke
    from pipelines.silver.invoker import EMPTY_QUARANTINE

    config = resolve_runtime(
        "silver", ["silver.py"], resolver=Mock(return_value=arguments)
    )
    identity = build_identity(config, expected_generation=0, expected_predecessor=None)
    inputs = {"quarantine_authorization": EMPTY_QUARANTINE}
    s3, dynamodb, control_client = Mock(), Mock(), Mock()
    with (
        patch("pipelines.silver.glue_job.verify_approval", return_value=identity),
        patch("pipelines.silver.glue_job.load_silver_inputs", return_value=inputs),
        patch(
            "pipelines.silver.glue_job.execute", return_value={"status": "PUBLISHED"}
        ) as execute,
    ):
        result = invoke(
            config,
            {
                "bronze_control_table": "bronze-control",
                "historical_inventory_key": "bronze/manifests/historical/test.json",
                "approval_version_id": "test",
                "approval_sha256": "d" * 64,
            },
            config.artifact_revision,
            s3,
            dynamodb,
            control_client,
        )
    assert result == {"status": "PUBLISHED"}
    dynamodb.Table.assert_called_once_with("bronze-control")
    actual_config, _, _, control, received_inputs = execute.call_args.args
    assert actual_config == config and received_inputs is inputs
    assert control.owner == config.execution_id and control.identity == identity
    assert control.store.table_name == config.control_table


@pytest.mark.parametrize("primary_error", [False, True])
def test_failing_unpersist_still_releases_the_other_frame(primary_error, caplog):
    from contextlib import ExitStack
    from unittest.mock import Mock

    pyspark = pytest.importorskip("pyspark")
    from pipelines.silver.distributed_execution import retain_family_frame

    first, second = Mock(), Mock()
    second.unpersist.side_effect = RuntimeError("synthetic cleanup error")

    def run():
        with ExitStack() as resources:
            retain_family_frame(resources, first)
            retain_family_frame(resources, second)
            if primary_error:
                raise ValueError("primary failure")

    if primary_error:
        with pytest.raises(ValueError, match="primary failure"):
            run()
    else:
        run()
    for frame in (first, second):
        frame.persist.assert_called_once_with(pyspark.StorageLevel.MEMORY_AND_DISK)
        frame.unpersist.assert_called_once_with()
    assert "Could not unpersist a Silver family DataFrame" in caplog.text
    assert "synthetic cleanup error" not in caplog.text
