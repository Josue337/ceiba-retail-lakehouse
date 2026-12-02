"""Conditional publication coordination for Silver."""

import json
import time
from uuid import uuid4

from pipelines.common.publication_identity import (
    publication_fingerprint,
    require_hex,
    require_text,
)

LEASE_SECONDS = 3600
RENEWAL_SECONDS = 300


class PublicationControl:
    """Coordinate publication attempts using transactional records."""

    def __init__(
        self,
        store,
        identity,
        *,
        bootstrap_authorized=False,
        clock=None,
        owner=None,
    ):
        self.store = store
        self.identity = json.loads(json.dumps(identity))
        self.fingerprint = publication_fingerprint(self.identity)
        self.run_id = f"RUN#{self.fingerprint}"
        self.owner = uuid4().hex if owner is None else require_hex(owner, 32, "owner")
        self.clock = clock or time.time
        self.bootstrap_authorized = bootstrap_authorized is True

        self.stage = self.identity.get("stage")
        if self.stage not in {"silver", "gold"}:
            raise ValueError("Unsupported publication stage")
        if (
            self.stage == "gold"
            and getattr(store, "pipeline_id", None) != "ceiba-retail-gold"
        ):
            raise ValueError("Gold recovery requires its own control namespace")

        generation = self.identity["expected_generation"]
        predecessor = self.identity["expected_predecessor"]

        if type(generation) is not int or generation < 0:
            raise ValueError("Invalid generation")

        if generation == 0:
            if predecessor is not None:
                raise ValueError("Invalid bootstrap predecessor")
        else:
            require_hex(predecessor, 64, "predecessor")

    def now(self):
        return int(self.clock())

    def read(self):
        return self.store.read("LOCK", "CURRENT", self.run_id)

    def commit(self, operations):
        self.store.commit(
            operations,
            request_token=uuid4().hex,
        )

    def matches_predecessor(self, current):
        generation = self.identity["expected_generation"]
        predecessor = self.identity["expected_predecessor"]

        if current is None:
            return generation == 0 and self.bootstrap_authorized

        return (
            current["generation"] == generation
            and current["fingerprint"] == predecessor
        )

    def claim(self):
        records = self.read()
        lock = records["LOCK"]
        current = records["CURRENT"]
        run = records[self.run_id]
        now = self.now()

        if run is not None and run["identity"] != self.identity:
            raise ValueError("Publication identity conflict")

        if run is not None and run["status"] == "PUBLISHED":
            if (
                current is not None
                and current["fingerprint"] == self.fingerprint
                and current["generation"] == self.identity["expected_generation"] + 1
            ):
                return {"status": "ALREADY_PUBLISHED", "run": run}

            return {"status": "REJECTED_STALE"}

        if not self.matches_predecessor(current):
            return {"status": "REJECTED_STALE"}

        if run is not None and run["status"] == "BLOCKED":
            return {"status": "BLOCKED"}

        if lock is not None and lock["lease_until"] > now:
            return {"status": "BUSY"}

        if run is not None and run["status"] not in {
            "IN_PROGRESS",
            "FAILED_RETRYABLE",
        }:
            raise ValueError("Invalid publication state")

        if run is not None and run["owner_token"] == self.owner:
            raise ValueError("Retry requires a new execution identity")

        fencing = 1 if lock is None else int(lock["fencing_token"]) + 1
        attempt = 1 if run is None else int(run["attempt"]) + 1

        new_lock = {
            "owner_token": self.owner,
            "fencing_token": fencing,
            "lease_until": now + LEASE_SECONDS,
            "active_fingerprint": self.fingerprint,
        }

        new_run = {
            "identity": self.identity,
            "fingerprint": self.fingerprint,
            "status": "IN_PROGRESS",
            "owner_token": self.owner,
            "fencing_token": fencing,
            "attempt": attempt,
            "expected_generation": self.identity["expected_generation"],
            "expected_predecessor": self.identity["expected_predecessor"],
        }

        self.commit(
            [
                self.store.check("CURRENT", current),
                self.store.replace("LOCK", lock, new_lock),
                self.store.replace(self.run_id, run, new_run),
            ]
        )

        return {
            "status": "CLAIMED",
            "fencing_token": fencing,
            "attempt": attempt,
        }

    def require_ownership(self, records, fencing_token):
        lock = records["LOCK"]
        run = records[self.run_id]

        if (
            lock is None
            or run is None
            or lock["owner_token"] != self.owner
            or lock["fencing_token"] != fencing_token
            or lock["active_fingerprint"] != self.fingerprint
            or lock["lease_until"] <= self.now()
            or run["owner_token"] != self.owner
            or run["fencing_token"] != fencing_token
            or run["status"] != "IN_PROGRESS"
            or run["identity"] != self.identity
        ):
            raise ValueError("Publication ownership lost")

        if not self.matches_predecessor(records["CURRENT"]):
            raise ValueError("Publication predecessor changed")

        return lock, run

    def renew(self, fencing_token):
        records = self.read()
        lock, run = self.require_ownership(records, fencing_token)

        renewed = {
            **lock,
            "lease_until": self.now() + LEASE_SECONDS,
        }

        self.commit(
            [
                self.store.check("CURRENT", records["CURRENT"]),
                self.store.check(self.run_id, run),
                self.store.replace("LOCK", lock, renewed),
            ]
        )

        return renewed["lease_until"]

    def release_values(self, lock):
        return {
            "owner_token": "",
            "active_fingerprint": "",
            "lease_until": 0,
            "fencing_token": lock["fencing_token"],
        }

    def validate_manifest(self, manifest, receipt_owner):
        if not isinstance(manifest, dict) or set(manifest) != {
            "manifest_key",
            "manifest_version_id",
            "manifest_sha256",
        }:
            raise ValueError("Invalid output manifest")

        expected = f"{self.stage}/runs/execution_id={receipt_owner}/_published.json"

        if manifest["manifest_key"] != expected:
            raise ValueError("Unexpected output manifest key")

        version = require_text(
            manifest["manifest_version_id"],
            "manifest version",
        )

        if version == "null":
            raise ValueError("Unversioned output manifest")

        require_hex(
            manifest["manifest_sha256"],
            64,
            "manifest digest",
        )

    def complete(self, fencing_token, manifest, *, recovery_owner=None):
        receipt_owner = self.owner
        if recovery_owner is not None:
            if self.stage != "gold":
                raise ValueError("Recovery owner is only valid for Gold")
            receipt_owner = require_hex(recovery_owner, 32, "receipt owner")
        self.validate_manifest(manifest, receipt_owner)

        records = self.read()
        lock, run = self.require_ownership(records, fencing_token)

        generation = self.identity["expected_generation"] + 1
        published_at = self.now()

        published = {
            **run,
            "status": "PUBLISHED",
            "generation": generation,
            "output_manifest": dict(manifest),
            "published_at": published_at,
        }

        current = {
            "generation": generation,
            "fingerprint": self.fingerprint,
            "output_manifest": dict(manifest),
            "published_at": published_at,
        }

        self.commit(
            [
                self.store.replace("CURRENT", records["CURRENT"], current),
                self.store.replace(self.run_id, run, published),
                self.store.replace("LOCK", lock, self.release_values(lock)),
            ]
        )

        return current

    def fail(self, fencing_token, *, retryable):
        if type(retryable) is not bool:
            raise ValueError("Invalid failure classification")

        records = self.read()
        lock, run = self.require_ownership(records, fencing_token)

        failed = {
            **run,
            "status": ("FAILED_RETRYABLE" if retryable else "BLOCKED"),
        }

        self.commit(
            [
                self.store.check("CURRENT", records["CURRENT"]),
                self.store.replace(self.run_id, run, failed),
                self.store.replace("LOCK", lock, self.release_values(lock)),
            ]
        )

        return failed["status"]
