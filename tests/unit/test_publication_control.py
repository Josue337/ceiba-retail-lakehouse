"""Local tests for transactional publication coordination."""

from copy import deepcopy

import pytest

from pipelines.common.control_store import ControlStore
from pipelines.common.glue_runtime import RuntimeConfig
from pipelines.common.publication_control import (
    LEASE_SECONDS,
    PublicationControl,
)
from pipelines.common.publication_identity import build_identity


class ConcurrentModification(RuntimeError):
    """Simulated conditional transaction failure."""


class MemoryDynamoDB:
    """Simulate atomic conditional writes without AWS."""

    def __init__(self):
        self.items = {}
        self.transactions = 0
        self.before_write = None
        self.lose_response = False

    def transact_get_items(self, *, TransactItems):
        responses = []

        for operation in TransactItems:
            key = operation["Get"]["Key"]["record_id"]["S"]
            item = self.items.get(key)

            responses.append({"Item": deepcopy(item)} if item else {})

        return {"Responses": responses}

    def transact_write_items(
        self,
        *,
        TransactItems,
        ClientRequestToken,
    ):
        if self.before_write is not None:
            callback = self.before_write
            self.before_write = None
            callback()

        pending = deepcopy(self.items)

        for operation in TransactItems:
            action = operation.get("Put") or operation["ConditionCheck"]

            key = (action.get("Item") or action["Key"])["record_id"]["S"]

            previous = self.items.get(key)

            condition = action["ConditionExpression"]

            if condition == "attribute_not_exists(#pk)":
                if previous is not None:
                    raise ConcurrentModification(key)

            elif condition == "#revision = :revision":
                expected = action["ExpressionAttributeValues"][":revision"]

                if previous is None or previous["revision"] != expected:
                    raise ConcurrentModification(key)

            else:
                raise AssertionError("Unexpected condition")

            if "Put" in operation:
                pending[key] = deepcopy(action["Item"])

        self.items = pending
        self.transactions += 1

        if self.lose_response:
            self.lose_response = False
            raise TimeoutError("Simulated lost response")

        return {}


@pytest.fixture
def database():
    return MemoryDynamoDB()


@pytest.fixture
def store(database):
    return ControlStore(database, "silver-test-control")


@pytest.fixture
def clock():
    return [100000]


def make_identity(generation=0, predecessor=None, version="v1"):
    config = RuntimeConfig(
        stage="silver",
        job_name="silver-test",
        bucket="ceiba-test-lakehouse",
        bucket_owner="123456789012",
        execution_id="a" * 32,
        control_table="silver-test-control",
        manifest_key="manifests/silver-input/test.json",
        manifest_version_id=version,
        manifest_sha256="b" * 64,
        artifact_revision="c" * 40,
    )

    return build_identity(
        config,
        expected_generation=generation,
        expected_predecessor=predecessor,
    )


def worker(store, clock, identity=None, *, bootstrap=True):
    return PublicationControl(
        store,
        identity or make_identity(),
        bootstrap_authorized=bootstrap,
        clock=lambda: clock[0],
    )


def manifest(control):
    return {
        "manifest_key": (f"silver/runs/execution_id={control.owner}/_published.json"),
        "manifest_version_id": "output-v1",
        "manifest_sha256": "d" * 64,
    }


def publish(control):
    claim = control.claim()

    assert claim["status"] == "CLAIMED"

    return control.complete(
        claim["fencing_token"],
        manifest(control),
    )


def test_bootstrap_requires_authorization(store, clock):
    control = worker(store, clock, bootstrap=False)

    assert control.claim()["status"] == "REJECTED_STALE"


def test_initial_claim(store, clock):
    control = worker(store, clock)

    result = control.claim()

    assert result["status"] == "CLAIMED"
    assert result["fencing_token"] == 1
    assert result["attempt"] == 1

    records = control.read()

    assert records["CURRENT"] is None
    assert records["LOCK"]["owner_token"] == control.owner
    assert records[control.run_id]["status"] == "IN_PROGRESS"


def test_busy_execution(store, clock):
    first = worker(store, clock)
    second = worker(store, clock)

    first.claim()

    assert second.claim()["status"] == "BUSY"


@pytest.mark.parametrize("second_version", ["v1", "conflicting-version"])
def test_concurrent_claim_is_atomic(database, store, clock, second_version):
    first = worker(store, clock)
    second = worker(store, clock, make_identity(version=second_version))

    database.before_write = second.claim

    with pytest.raises(ConcurrentModification):
        first.claim()

    records = second.read()

    assert records["LOCK"]["owner_token"] == second.owner
    assert records[second.run_id]["owner_token"] == second.owner
    assert first.read()[first.run_id] == (
        records[second.run_id] if second_version == "v1" else None
    )
    assert database.transactions == 1


def test_expired_lease_recovery(store, clock):
    first = worker(store, clock)

    first.claim()

    clock[0] += LEASE_SECONDS

    second = worker(store, clock)
    result = second.claim()

    assert result["status"] == "CLAIMED"
    assert result["attempt"] == 2
    assert result["fencing_token"] == 2


def test_old_worker_cannot_publish(store, clock):
    first = worker(store, clock)
    claim = first.claim()

    clock[0] += LEASE_SECONDS

    second = worker(store, clock)
    second.claim()

    with pytest.raises(ValueError, match="ownership lost"):
        first.complete(
            claim["fencing_token"],
            manifest(first),
        )

    assert second.read()["CURRENT"] is None


def test_renew_lease(store, clock):
    control = worker(store, clock)
    claim = control.claim()

    clock[0] += 300

    renewed = control.renew(claim["fencing_token"])

    assert renewed == clock[0] + LEASE_SECONDS
    assert control.read()["LOCK"]["lease_until"] == renewed


def test_expired_lease_cannot_renew(store, clock):
    control = worker(store, clock)
    claim = control.claim()

    clock[0] += LEASE_SECONDS

    with pytest.raises(ValueError, match="ownership lost"):
        control.renew(claim["fencing_token"])


def test_successful_publication(store, clock):
    control = worker(store, clock)
    current = publish(control)

    records = control.read()

    assert current["generation"] == 1
    assert records["CURRENT"]["fingerprint"] == control.fingerprint
    assert records[control.run_id]["status"] == "PUBLISHED"
    assert records["LOCK"]["lease_until"] == 0
    assert records["LOCK"]["fencing_token"] == 1


def test_published_replay_has_no_writes(database, store, clock):
    first = worker(store, clock)

    publish(first)

    before = database.transactions

    second = worker(store, clock)

    assert second.claim()["status"] == "ALREADY_PUBLISHED"
    assert database.transactions == before


def test_next_generation(store, clock):
    first = worker(store, clock)
    publish(first)

    second = worker(
        store,
        clock,
        make_identity(1, first.fingerprint, "v2"),
    )

    current = publish(second)

    assert current["generation"] == 2
    assert second.read()["LOCK"]["fencing_token"] == 2


def test_historical_replay_rejected(store, clock):
    first = worker(store, clock)
    publish(first)

    second = worker(
        store,
        clock,
        make_identity(1, first.fingerprint, "v2"),
    )

    publish(second)

    historical = worker(store, clock)

    assert historical.claim()["status"] == "REJECTED_STALE"


def test_failure_preserves_current(store, clock):
    first = worker(store, clock)
    publish(first)

    before = first.read()["CURRENT"]

    second = worker(
        store,
        clock,
        make_identity(1, first.fingerprint, "v2"),
    )

    claim = second.claim()

    assert (
        second.fail(
            claim["fencing_token"],
            retryable=True,
        )
        == "FAILED_RETRYABLE"
    )

    assert second.read()["CURRENT"] == before


def test_retryable_failure_can_reclaim(store, clock):
    first = worker(store, clock)
    claim = first.claim()

    first.fail(claim["fencing_token"], retryable=True)

    second = worker(store, clock)
    result = second.claim()

    assert result["status"] == "CLAIMED"
    assert result["attempt"] == 2
    assert result["fencing_token"] == 2


def test_blocked_failure_cannot_reclaim(store, clock):
    first = worker(store, clock)
    claim = first.claim()

    first.fail(claim["fencing_token"], retryable=False)

    second = worker(store, clock)

    assert second.claim()["status"] == "BLOCKED"


def test_wrong_manifest_rejected(store, clock):
    control = worker(store, clock)
    claim = control.claim()

    invalid = {
        **manifest(control),
        "manifest_key": "silver/runs/foreign/_published.json",
    }

    with pytest.raises(ValueError, match="manifest key"):
        control.complete(claim["fencing_token"], invalid)

    assert control.read()["CURRENT"] is None


def test_lost_publication_response(database, store, clock):
    first = worker(store, clock)
    claim = first.claim()

    database.lose_response = True

    current = first.complete(
        claim["fencing_token"],
        manifest(first),
    )

    assert current["generation"] == 1

    before = database.transactions

    second = worker(store, clock)

    assert second.claim()["status"] == "ALREADY_PUBLISHED"
    assert database.transactions == before


def test_lost_claim_response(database, store, clock):
    control = worker(store, clock)

    database.lose_response = True

    result = control.claim()

    assert result["status"] == "CLAIMED"
    assert result["fencing_token"] == 1
    assert result["attempt"] == 1
    assert database.transactions == 1


def test_lost_renewal_response(database, store, clock):
    control = worker(store, clock)
    claim = control.claim()

    clock[0] += 300
    database.lose_response = True

    renewed = control.renew(claim["fencing_token"])

    assert renewed == clock[0] + LEASE_SECONDS
    assert control.read()["LOCK"]["lease_until"] == renewed
    assert database.transactions == 2


def test_lost_failure_response(database, store, clock):
    control = worker(store, clock)
    claim = control.claim()

    database.lose_response = True

    status = control.fail(
        claim["fencing_token"],
        retryable=True,
    )

    assert status == "FAILED_RETRYABLE"
    assert control.read()["CURRENT"] is None
    assert control.read()["LOCK"]["lease_until"] == 0
    assert database.transactions == 2


def test_unconfirmed_transaction_stops(database, store, clock, monkeypatch):
    control = worker(store, clock)

    def timeout_before_commit(**kwargs):
        raise TimeoutError("Unconfirmed transaction")

    monkeypatch.setattr(
        database,
        "transact_write_items",
        timeout_before_commit,
    )

    with pytest.raises(TimeoutError):
        control.claim()

    assert control.read()["CURRENT"] is None
    assert control.read()["LOCK"] is None
    assert database.transactions == 0


def test_gold_remains_disabled(store, clock):
    identity = make_identity()
    identity["stage"] = "gold"

    with pytest.raises(ValueError, match="Gold recovery"):
        worker(store, clock, identity)
