"""Test the incremental Bronze orchestration lifecycle."""

import sys
from types import ModuleType
from unittest.mock import Mock, patch

import pytest

from pipelines.bronze import incremental_job as job
from pipelines.bronze.incremental_reader import LandingReference


@pytest.fixture
def context(monkeypatch):
    reference = LandingReference(
        bucket="ceiba-test-lakehouse",
        batch_id="lote_01",
        manifest_key=("artifacts/manifests/incremental/lote=01/_published.json"),
        manifest_version_id="landing-version",
        manifest_sha256="a" * 64,
    )

    manifest = {
        "batch_id": "lote_01",
        "batch_sha256": "b" * 64,
        "ingested_at": "2026-12-01T12:00:00+00:00",
    }

    expected = {
        "cliente": 2,
        "factura": 3,
        "detalle_factura": 5,
        "pago_factura": 4,
    }

    reports = [{"table": name, "rows": count} for name, count in expected.items()]

    s3 = Mock()
    s3.get_bucket_versioning.return_value = {"Status": "Enabled"}

    control = Mock()
    control.owner = "c" * 32

    item = {"status": "IN_PROGRESS"}

    control.claim.return_value = item
    control.renew.return_value = item

    metadata = {
        "manifest_key": (
            f"bronze/incremental/lote=01/runs/{control.owner}/_published.json"
        ),
        "manifest_version_id": "bronze-version",
        "manifest_sha256": "d" * 64,
    }

    distributed = ModuleType("pipelines.bronze.incremental_distributed")
    transform = Mock(return_value={name: Mock() for name in expected})
    distributed.transform_verified_batch = transform

    monkeypatch.setitem(
        sys.modules,
        distributed.__name__,
        distributed,
    )

    landing_table = Mock(spec_set=["name", "get_item"])
    landing_table.name = "ceiba-test-batches"

    etl_table = Mock(spec_set=["name", "get_item", "put_item"])
    etl_table.name = "ceiba-test-etl-batches"

    return {
        "reference": reference,
        "manifest": manifest,
        "expected": expected,
        "reports": reports,
        "s3": s3,
        "landing_table": landing_table,
        "etl_table": etl_table,
        "control": control,
        "item": item,
        "metadata": metadata,
        "transform": transform,
    }


@pytest.fixture
def dependencies(context):
    c = context

    with (
        patch.object(
            job,
            "read_published_manifest",
            return_value=(
                c["manifest"],
                {"destination_owner": "123456789012"},
            ),
        ),
        patch.object(
            job,
            "load_contract",
            return_value=({}, "e" * 64),
        ),
        patch.object(
            job,
            "expected_bronze_counts",
            return_value=c["expected"],
        ),
        patch.object(
            job,
            "BronzeControl",
            return_value=c["control"],
        ),
        patch.object(
            job,
            "read_published_batch",
            return_value=(c["manifest"], {}),
        ) as read,
        patch.object(
            job,
            "write_batch",
            return_value=c["reports"],
        ) as write,
        patch.object(
            job,
            "publish_manifest",
            return_value=c["metadata"],
        ) as publish,
        patch.object(
            job,
            "verify_published",
            return_value={
                "status": "ALREADY_PUBLISHED",
                "rows": 14,
            },
        ) as verify,
    ):
        yield {
            "read": read,
            "write": write,
            "publish": publish,
            "verify": verify,
        }


def execute(context):
    return job.run(
        Mock(),
        context["s3"],
        context["landing_table"],
        context["etl_table"],
        context["reference"],
    )


def test_successful_orchestration(context, dependencies):
    result = execute(context)

    assert result["status"] == "PUBLISHED"
    assert result["rows"] == 14

    context["transform"].assert_called_once()
    dependencies["write"].assert_called_once()
    dependencies["publish"].assert_called_once()

    context["control"].complete.assert_called_once_with(
        context["item"],
        context["metadata"],
    )

    context["control"].fail.assert_not_called()


def test_published_batch_is_not_reprocessed(context, dependencies):
    context["control"].claim.return_value = {"status": "PUBLISHED"}

    result = execute(context)

    assert result["status"] == "ALREADY_PUBLISHED"

    dependencies["verify"].assert_called_once()
    dependencies["read"].assert_not_called()
    dependencies["write"].assert_not_called()
    dependencies["publish"].assert_not_called()
    context["transform"].assert_not_called()


def test_disabled_versioning_prevents_processing(context, dependencies):
    context["s3"].get_bucket_versioning.return_value = {"Status": "Suspended"}

    with pytest.raises(ValueError, match="versioning"):
        execute(context)

    context["control"].claim.assert_not_called()
    dependencies["write"].assert_not_called()


def test_count_mismatch_prevents_publication(context, dependencies):
    dependencies["write"].return_value = []

    with pytest.raises(ValueError, match="reconciliation"):
        execute(context)

    dependencies["publish"].assert_not_called()
    context["control"].complete.assert_not_called()

    context["control"].fail.assert_called_once_with(
        context["item"],
        retryable=False,
    )


def test_transient_failure_is_retryable(context, dependencies):
    dependencies["write"].side_effect = RuntimeError("Temporary storage failure")

    with pytest.raises(RuntimeError):
        execute(context)

    dependencies["publish"].assert_not_called()
    context["control"].complete.assert_not_called()

    context["control"].fail.assert_called_once_with(
        context["item"],
        retryable=True,
    )


def test_manifest_failure_prevents_completion(context, dependencies):
    dependencies["publish"].side_effect = RuntimeError("Manifest publication failed")

    with pytest.raises(RuntimeError):
        execute(context)

    context["control"].complete.assert_not_called()
    context["control"].fail.assert_called_once()


@pytest.fixture
def isolated_control(context, monkeypatch):
    """Exercise the real controller with isolated simulated tables."""
    from copy import deepcopy

    from pipelines.bronze.incremental_reader import read_landing_control

    c = context
    reference = c["reference"]
    landing = c["landing_table"]
    etl = c["etl_table"]

    landing_item = {
        "batch_id": reference.batch_id,
        "stage": "landing",
        "status": "PUBLISHED",
        "destination_bucket": reference.bucket,
        "destination_owner": "123456789012",
        "manifest_key": reference.manifest_key,
        "manifest_version_id": reference.manifest_version_id,
        "manifest_sha256": reference.manifest_sha256,
        "batch_sha256": c["manifest"]["batch_sha256"],
        "ingested_at": c["manifest"]["ingested_at"],
    }

    original = deepcopy(landing_item)
    state = {"item": None}

    def landing_read(**kwargs):
        assert kwargs["Key"] == {
            "batch_id": reference.batch_id,
            "stage": "landing",
        }
        assert kwargs["ConsistentRead"] is True
        return {"Item": deepcopy(landing_item)}

    def etl_read(**kwargs):
        assert kwargs["Key"] == {
            "batch_id": reference.batch_id,
            "stage": "bronze",
        }
        assert kwargs["ConsistentRead"] is True

        if state["item"] is None:
            return {}

        return {"Item": deepcopy(state["item"])}

    def etl_write(**kwargs):
        item = kwargs["Item"]

        assert item["stage"] == "bronze"
        assert item["batch_id"] == reference.batch_id
        assert kwargs["ConditionExpression"]

        state["item"] = deepcopy(item)
        return {}

    landing.get_item.side_effect = landing_read
    etl.get_item.side_effect = etl_read
    etl.put_item.side_effect = etl_write

    def read_manifest(s3, table, ref):
        assert table is landing
        item = read_landing_control(table, ref)
        return c["manifest"], item

    def read_batch(s3, table, ref):
        assert table is landing
        read_landing_control(table, ref)
        return c["manifest"], {}

    def write_batch(*args):
        renew = args[-1]
        renew()
        return c["reports"]

    def publish(s3, bucket, owner, key, manifest):
        from pipelines.ingestion.incremental_source import (
            canonical_json,
            digest,
        )

        return {
            "manifest_key": key,
            "manifest_version_id": "bronze-version",
            "manifest_sha256": digest(canonical_json(manifest)),
        }

    monkeypatch.setattr(
        job,
        "read_published_manifest",
        Mock(side_effect=read_manifest),
    )

    monkeypatch.setattr(
        job,
        "read_published_batch",
        Mock(side_effect=read_batch),
    )

    monkeypatch.setattr(
        job,
        "load_contract",
        Mock(return_value=({}, "e" * 64)),
    )

    monkeypatch.setattr(
        job,
        "expected_bronze_counts",
        Mock(return_value=c["expected"]),
    )

    monkeypatch.setattr(
        job,
        "write_batch",
        Mock(side_effect=write_batch),
    )

    monkeypatch.setattr(
        job,
        "publish_manifest",
        Mock(side_effect=publish),
    )

    monkeypatch.setattr(
        job,
        "verify_published",
        Mock(
            return_value={
                "status": "ALREADY_PUBLISHED",
                "rows": 14,
            }
        ),
    )

    yield state

    assert landing_item == original

    assert all(operation[0] == "get_item" for operation in landing.method_calls)

    assert all(
        operation[0] in {"get_item", "put_item"} for operation in etl.method_calls
    )


def test_isolated_publication(context, isolated_control):
    result = execute(context)

    assert result["status"] == "PUBLISHED"
    assert result["rows"] == 14

    item = isolated_control["item"]

    assert item["status"] == "PUBLISHED"
    assert item["stage"] == "bronze"
    assert item["attempt"] == 1
    assert item["manifest_key"] == result["manifest_key"]
    assert item["manifest_version_id"] == result["manifest_version_id"]
    assert item["manifest_sha256"] == result["manifest_sha256"]

    assert context["landing_table"].get_item.call_count == 2
    assert context["etl_table"].put_item.call_count >= 2


def test_isolated_idempotent_recovery(context, isolated_control):
    execute(context)

    published = isolated_control["item"].copy()

    context["etl_table"].put_item.reset_mock()
    job.write_batch.reset_mock()
    job.publish_manifest.reset_mock()
    job.read_published_batch.reset_mock()

    result = execute(context)

    assert result["status"] == "ALREADY_PUBLISHED"
    assert isolated_control["item"] == published

    context["etl_table"].put_item.assert_not_called()
    job.write_batch.assert_not_called()
    job.publish_manifest.assert_not_called()
    job.read_published_batch.assert_not_called()

    job.verify_published.assert_called_once_with(
        context["s3"],
        context["reference"],
        "123456789012",
        published,
        context["expected"],
    )


def test_isolated_retry_after_failure(context, isolated_control):
    original = job.write_batch.side_effect

    job.write_batch.side_effect = RuntimeError("Temporary storage failure")

    with pytest.raises(RuntimeError):
        execute(context)

    failed = isolated_control["item"].copy()

    assert failed["status"] == "FAILED_RETRYABLE"
    assert failed["attempt"] == 1

    job.write_batch.side_effect = original

    result = execute(context)

    assert result["status"] == "PUBLISHED"
    assert isolated_control["item"]["attempt"] == 2


def test_isolated_busy_batch(context, isolated_control):
    from pipelines.bronze.incremental_control import BronzeControl

    control = BronzeControl(
        context["etl_table"],
        context["reference"],
        context["manifest"]["batch_sha256"],
        "123456789012",
    )

    control.claim()

    context["etl_table"].put_item.reset_mock()

    with pytest.raises(ValueError, match="busy"):
        execute(context)

    context["etl_table"].put_item.assert_not_called()
    job.write_batch.assert_not_called()
    job.publish_manifest.assert_not_called()


def test_isolated_expired_lease_recovery(context, isolated_control):
    from pipelines.bronze.incremental_control import (
        BronzeControl,
        now_epoch,
    )

    control = BronzeControl(
        context["etl_table"],
        context["reference"],
        context["manifest"]["batch_sha256"],
        "123456789012",
    )

    control.claim()

    isolated_control["item"]["lease_until"] = now_epoch() - 1

    result = execute(context)

    assert result["status"] == "PUBLISHED"
    assert isolated_control["item"]["attempt"] == 2

    assert any(
        "#lease_until <= :now" in call.kwargs["ConditionExpression"]
        for call in context["etl_table"].put_item.call_args_list
    )


@pytest.mark.parametrize("same_object", [True, False])
def test_reject_shared_control_table(context, same_object):
    landing = context["landing_table"]

    etl = landing if same_object else Mock(spec_set=["name", "get_item", "put_item"])
    etl.name = landing.name

    assert etl.name == landing.name

    with pytest.raises(ValueError, match="must be different"):
        job.run(
            Mock(),
            context["s3"],
            landing,
            etl,
            context["reference"],
        )

    landing.get_item.assert_not_called()
    context["s3"].get_bucket_versioning.assert_not_called()
