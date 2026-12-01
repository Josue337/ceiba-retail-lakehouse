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

    return {
        "reference": reference,
        "manifest": manifest,
        "expected": expected,
        "reports": reports,
        "s3": s3,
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
        Mock(),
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
