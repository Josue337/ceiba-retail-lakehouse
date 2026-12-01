"""Unit tests for incremental Bronze execution control."""

from unittest.mock import Mock

import pytest
from botocore.exceptions import ClientError

from pipelines.bronze.incremental_control import (
    LEASE_SECONDS,
    BronzeControl,
    now_epoch,
)
from pipelines.bronze.incremental_reader import LandingReference


@pytest.fixture
def table():
    return Mock()


@pytest.fixture
def control(table):
    reference = LandingReference(
        bucket="ceiba-test-lakehouse",
        batch_id="lote_01",
        manifest_key=("artifacts/manifests/incremental/lote=01/_published.json"),
        manifest_version_id="landing-version-01",
        manifest_sha256="a" * 64,
    )

    return BronzeControl(
        table,
        reference,
        "b" * 64,
        "123456789012",
    )


@pytest.fixture
def claimed(control, table):
    table.get_item.return_value = {}
    return control.claim()


@pytest.fixture
def manifest(control):
    return {
        "manifest_key": (
            f"bronze/incremental/lote=01/runs/{control.owner}/_published.json"
        ),
        "manifest_version_id": "bronze-version-01",
        "manifest_sha256": "c" * 64,
    }


def test_claim_new_batch(control, table, claimed):
    assert claimed["batch_id"] == "lote_01"
    assert claimed["stage"] == "bronze"
    assert claimed["status"] == "IN_PROGRESS"
    assert claimed["attempt"] == 1
    assert claimed["owner_token"] == control.owner
    assert claimed["lease_until"] > now_epoch()

    table.get_item.assert_called_once_with(
        Key={"batch_id": "lote_01", "stage": "bronze"},
        ConsistentRead=True,
    )

    table.put_item.assert_called_once_with(
        Item=claimed,
        ConditionExpression="attribute_not_exists(#batch_id)",
        ExpressionAttributeNames={"#batch_id": "batch_id"},
    )


def test_reject_busy_batch(control, table, claimed):
    table.get_item.return_value = {"Item": claimed}

    with pytest.raises(ValueError, match="busy"):
        control.claim()


def test_reject_identity_conflict(control, table, claimed):
    changed = {**claimed, "batch_sha256": "d" * 64}
    table.get_item.return_value = {"Item": changed}

    with pytest.raises(ValueError, match="identity conflict"):
        control.claim()


def test_reclaim_expired_batch(control, table, claimed):
    expired = {
        **claimed,
        "owner_token": "previous-owner",
        "lease_until": now_epoch() - 1,
    }

    table.get_item.return_value = {"Item": expired}

    result = control.claim()

    assert result["attempt"] == 2
    assert result["owner_token"] == control.owner
    assert result["status"] == "IN_PROGRESS"

    request = table.put_item.call_args.kwargs
    assert "#lease_until <= :now" in request["ConditionExpression"]


def test_retry_failed_batch(control, table, claimed):
    failed = control.fail(claimed, retryable=True)
    table.get_item.return_value = {"Item": failed}

    result = control.claim()

    assert result["attempt"] == 2
    assert result["status"] == "IN_PROGRESS"


def test_reject_blocked_batch(control, table, claimed):
    blocked = control.fail(claimed, retryable=False)
    table.get_item.return_value = {"Item": blocked}

    with pytest.raises(ValueError, match="blocked"):
        control.claim()


def test_renew_lease(control, claimed):
    result = control.renew(claimed)

    assert result["lease_until"] >= claimed["lease_until"]
    assert result["lease_until"] <= now_epoch() + LEASE_SECONDS
    assert result["owner_token"] == control.owner


def test_complete_batch(control, claimed, manifest):
    result = control.complete(claimed, manifest)

    assert result["status"] == "PUBLISHED"
    assert result["manifest_key"] == manifest["manifest_key"]
    assert result["manifest_sha256"] == manifest["manifest_sha256"]
    assert result["manifest_version_id"] == manifest["manifest_version_id"]
    assert "owner_token" not in result
    assert "lease_until" not in result
    assert "published_at" in result


def test_published_batch_is_not_claimed_again(control, table, claimed, manifest):
    published = control.complete(claimed, manifest)

    table.get_item.return_value = {"Item": published}
    table.put_item.reset_mock()

    result = control.claim()

    assert result == published
    table.put_item.assert_not_called()


def test_reject_expired_lease(control, claimed, manifest):
    expired = {**claimed, "lease_until": now_epoch() - 1}

    with pytest.raises(ValueError, match="lease lost"):
        control.complete(expired, manifest)


def test_reject_foreign_owner(control, claimed, manifest):
    foreign = {**claimed, "owner_token": "another-owner"}

    with pytest.raises(ValueError, match="lease lost"):
        control.complete(foreign, manifest)


def test_reject_invalid_manifest_hash(control, claimed, manifest):
    invalid = {**manifest, "manifest_sha256": "invalid"}

    with pytest.raises(ValueError):
        control.complete(claimed, invalid)


def test_reject_invalid_manifest_version(control, claimed, manifest):
    invalid = {**manifest, "manifest_version_id": "null"}

    with pytest.raises(ValueError):
        control.complete(claimed, invalid)


def test_reject_concurrent_update(control, table, claimed, manifest):
    table.put_item.side_effect = ClientError(
        {
            "Error": {
                "Code": "ConditionalCheckFailedException",
                "Message": "Concurrent update",
            }
        },
        "PutItem",
    )

    with pytest.raises(ValueError, match="ownership lost"):
        control.complete(claimed, manifest)


def test_retryable_failure(control, claimed):
    result = control.fail(claimed, retryable=True)

    assert result["status"] == "FAILED_RETRYABLE"


def test_non_retryable_failure(control, claimed):
    result = control.fail(claimed, retryable=False)

    assert result["status"] == "BLOCKED"


@pytest.mark.parametrize(
    "key",
    [
        "",
        "bronze/incremental/lote=02/_published.json",
        "bronze/incremental/lote=01/runs/foreign/_published.json",
        "landing/incremental/lote=01/_published.json",
    ],
)
def test_reject_invalid_manifest_key(control, table, claimed, manifest, key):
    invalid = {**manifest, "manifest_key": key}
    table.put_item.reset_mock()

    with pytest.raises(ValueError, match="Unexpected Bronze manifest key"):
        control.complete(claimed, invalid)

    table.put_item.assert_not_called()


def test_conditional_attribute_aliases(control, table, claimed):
    control.renew(claimed)

    request = table.put_item.call_args.kwargs
    names = request["ExpressionAttributeNames"]

    assert names["#status"] == "status"
    assert names["#attempt"] == "attempt"
    assert names["#lease_until"] == "lease_until"
    assert names["#owner_token"] == "owner_token"

    for index, name in enumerate(control.identity):
        assert names[f"#identity{index}"] == name
