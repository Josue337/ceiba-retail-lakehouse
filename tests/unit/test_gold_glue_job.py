"""Verify Gold's runtime only opens the approved warehouse."""

from contextlib import nullcontext
from unittest.mock import Mock

import pytest

from pipelines.common.publication_identity import build_identity
from pipelines.gold.glue_job import invoke, prepare_execution
from pipelines.gold.invoker import verify_invocation
from tests.unit.test_phase2_publication import CONFIG


@pytest.fixture
def request_args():
    base = "arn:aws:secretsmanager:us-east-2:111111111111:secret:"
    return {
        "JOB_NAME": "ceiba-gold",
        "bucket": CONFIG.bucket,
        "bucket_owner": CONFIG.bucket_owner,
        "execution_id": CONFIG.execution_id,
        "etl_control_table": "gold-control",
        "input_manifest_key": f"silver/runs/execution_id={CONFIG.execution_id}/"
        "_published.json",
        "input_manifest_version_id": "silver-v1",
        "input_manifest_sha256": "b" * 64,
        "artifact_revision": "c" * 40,
        "silver_control_table": "silver-control",
        "approval_version_id": "approved-v1",
        "approval_sha256": "d" * 64,
        "hmac_secret_id": f"{base}synthetic-hmac",
        "hmac_secret_version_id": "h" * 32,
        "warehouse_secret_id": f"{base}synthetic-warehouse",
        "warehouse_secret_version_id": "w" * 32,
        "timestamp_basis": "utc",
    }


def test_gold_invoker_requires_persisted_approval(monkeypatch, request_args):
    config, args = prepare_execution(["gold.py"], Mock(return_value=request_args))
    s3, ddb, secrets = Mock(), Mock(), Mock()
    approved = Mock(side_effect=ValueError("approval denied"))
    connect = Mock()
    monkeypatch.setattr("pipelines.gold.glue_job.verify_invocation", approved)
    monkeypatch.setattr("pipelines.gold.glue_job.connect_warehouse", connect)
    with pytest.raises(ValueError, match="approval denied"):
        invoke(config, args, config.artifact_revision, s3, ddb, secrets)
    secrets.get_secret_value.assert_not_called()
    ddb.transact_get_items.assert_not_called()
    connect.assert_not_called()


def test_gold_approval_binds_warehouse_version_and_routes_controls(
    monkeypatch, request_args
):
    config, args = prepare_execution(["gold.py"], Mock(return_value=request_args))
    identity = build_identity(
        config,
        expected_generation=0,
        expected_predecessor=None,
        gold_options={
            "hmac_secret_id": args["hmac_secret_id"],
            "hmac_secret_version_id": args["hmac_secret_version_id"],
            "timestamp_basis": "utc",
            "warehouse_model_version": "optimized-v1",
        },
    )
    approval = {
        "schema_version": "1.0.0",
        "stage": "gold-release-approval",
        "job_name": config.job_name,
        "execution_id": config.execution_id,
        "silver_control_table": args["silver_control_table"],
        "etl_control_table": config.control_table,
        "identity": identity,
        "warehouse_secret": {
            "id": args["warehouse_secret_id"],
            "version_id": args["warehouse_secret_version_id"],
        },
        "expires_at": 200,
    }
    s3, ddb, secrets = Mock(), Mock(), Mock()
    read = Mock(return_value=approval)
    monkeypatch.setattr("pipelines.gold.invoker.read_reference", read)
    assert verify_invocation(
        s3, config, args, config.artifact_revision, clock=lambda: 100
    ) == (identity, None)
    with pytest.raises(ValueError, match="does not match"):
        verify_invocation(
            s3,
            config,
            {**args, "warehouse_secret_version_id": "x" * 32},
            config.artifact_revision,
            clock=lambda: 100,
        )
    monkeypatch.setattr(
        "pipelines.gold.glue_job.verify_invocation",
        lambda *args: verify_invocation(*args, clock=lambda: 100),
    )
    secret = Mock(return_value={})
    monkeypatch.setattr("pipelines.gold.glue_job.read_secret", secret)
    connection = object()
    monkeypatch.setattr(
        "pipelines.gold.glue_job.connect_warehouse", lambda *_: nullcontext(connection)
    )
    execute = Mock(return_value={"status": "PUBLISHED"})
    monkeypatch.setattr("pipelines.gold.glue_job.execute", execute)
    assert (
        invoke(config, args, config.artifact_revision, s3, ddb, secrets)["status"]
        == "PUBLISHED"
    )
    secret.assert_called_once_with(
        secrets,
        args["warehouse_secret_id"],
        version_id=args["warehouse_secret_version_id"],
    )
    _, _, _, actual_connection, silver, control = execute.call_args.args
    assert actual_connection is connection
    assert (
        silver.table_name == "silver-control" and silver.pipeline_id == "ceiba-retail"
    )
    assert control.store.table_name == "gold-control"
    assert control.store.pipeline_id == "ceiba-retail-gold"
    assert control.owner == config.execution_id
    assert execute.call_args.kwargs == {"backfill": None}


def test_gold_rejects_wrong_region_or_flag_duplicates(request_args):
    request_args["hmac_secret_id"] = request_args["hmac_secret_id"].replace(
        "us-east-2", "us-east-1"
    )
    with pytest.raises(ValueError, match="regional secret ARN"):
        prepare_execution(["gold.py"], Mock(return_value=request_args))
    with pytest.raises(ValueError, match="Repeated"):
        prepare_execution(["gold.py", "--bucket=one", "--bucket=two"], Mock())


def test_gold_checks_silver_manifest_identity_and_exact_object_paths(request_args):
    from dataclasses import replace

    from pipelines.common.publication_identity import publication_fingerprint
    from pipelines.gold.distributed_execution import validate_manifest
    from pipelines.silver.execution import INVENTORY

    config, _ = prepare_execution(["gold.py"], Mock(return_value=request_args))
    silver_config = replace(
        config,
        stage="silver",
        manifest_key="manifests/silver-input/synthetic.json",
    )
    identity = build_identity(
        silver_config, expected_generation=0, expected_predecessor=None
    )
    fingerprint = publication_fingerprint(identity)
    current = {"generation": 1, "fingerprint": fingerprint}
    run = {"owner_token": config.execution_id, "identity": identity}
    prefix = f"silver/runs/execution_id={config.execution_id}/"
    reports = [
        {
            "group": group,
            "table": table,
            "rows": 1,
            "objects": [
                {
                    "key": f"{prefix}{group}/{table}/part-0.snappy.parquet",
                    "size_bytes": 128,
                    "version_id": "synthetic-v1",
                    "etag": f'"{"a" * 32}"',
                }
            ],
        }
        for group, tables in INVENTORY.items()
        for table in sorted(tables)
    ]
    manifest = {
        "schema_version": "1.0.0",
        "stage": "silver",
        "execution_id": config.execution_id,
        "fingerprint": fingerprint,
        "identity": identity,
        "generation": 1,
        "tables": reports,
        "total_rows": len(reports),
    }
    validate_manifest(config, manifest, current, run)
    with pytest.raises(ValueError, match="Unverified Silver"):
        validate_manifest(
            replace(config, bucket_owner="2" * 12), manifest, current, run
        )
    reports[0]["objects"][0]["key"] = f"{prefix}foreign/part-0.parquet"
    with pytest.raises(ValueError, match="Invalid Silver Parquet object"):
        validate_manifest(config, manifest, current, run)
