"""DynamoDB coordination for incremental Bronze publications."""

import time
import uuid
from datetime import UTC, datetime

from botocore.exceptions import ClientError

from pipelines.bronze.incremental_manifest import (
    batch_number,
    validate_sha256,
    validate_version_id,
)

LEASE_SECONDS = 3600


def now_epoch():
    return int(time.time())


class BronzeControl:
    """Coordinate incremental Bronze batch executions."""

    def __init__(self, table, reference, batch_sha256, destination_owner):
        self.number = batch_number(
            reference.batch_id, allow_september=reference.approval_sha256 is not None
        )
        validate_sha256(batch_sha256)

        self.table = table
        self.owner = uuid.uuid4().hex
        self.key = {
            "batch_id": reference.batch_id,
            "stage": "bronze",
        }
        self.identity = {
            "batch_sha256": batch_sha256,
            "destination_bucket": reference.bucket,
            "destination_owner": destination_owner,
            "landing_manifest_key": reference.manifest_key,
            "landing_manifest_version_id": reference.manifest_version_id,
            "landing_manifest_sha256": reference.manifest_sha256,
        }

    def read(self):
        return self.table.get_item(Key=self.key, ConsistentRead=True).get("Item")

    def claim(self):
        current = self.read()
        now = now_epoch()

        if current is None:
            item = {
                **self.key,
                **self.identity,
                "status": "IN_PROGRESS",
                "owner_token": self.owner,
                "lease_until": now + LEASE_SECONDS,
                "attempt": 1,
                "started_at": datetime.fromtimestamp(now, UTC).isoformat(),
            }
            self.table.put_item(
                Item=item,
                ConditionExpression="attribute_not_exists(#batch_id)",
                ExpressionAttributeNames={"#batch_id": "batch_id"},
            )
            return item

        if any(current.get(k) != v for k, v in self.identity.items()):
            raise ValueError("Bronze batch identity conflict")

        status = current["status"]

        if status == "PUBLISHED":
            return current

        if status == "BLOCKED":
            raise ValueError("Bronze batch is blocked")

        if status not in {"IN_PROGRESS", "FAILED_RETRYABLE"}:
            raise ValueError("Invalid Bronze batch state")

        if status == "IN_PROGRESS" and current["lease_until"] > now:
            raise ValueError("Bronze batch is busy")

        updated = {
            **current,
            "status": "IN_PROGRESS",
            "owner_token": self.owner,
            "lease_until": now + LEASE_SECONDS,
            "attempt": current["attempt"] + 1,
            "started_at": datetime.fromtimestamp(now, UTC).isoformat(),
        }

        self.replace(current, updated, reclaim=True)
        return updated

    def replace(self, current, updated, *, reclaim=False):
        condition = (
            "#status = :status "
            "AND #owner_token = :owner "
            "AND #lease_until = :lease "
            "AND #attempt = :attempt"
        )
        values = {
            ":status": current["status"],
            ":owner": current["owner_token"],
            ":lease": current["lease_until"],
            ":attempt": current["attempt"],
        }

        names = {
            "#status": "status",
            "#owner_token": "owner_token",
            "#lease_until": "lease_until",
            "#attempt": "attempt",
        }

        for index, (name, value) in enumerate(self.identity.items()):
            placeholder = f":identity{index}"
            alias = f"#identity{index}"
            names[alias] = name
            condition += f" AND {alias} = {placeholder}"
            values[placeholder] = value

        if reclaim:
            if current["status"] == "IN_PROGRESS":
                condition += " AND #lease_until <= :now"
                values[":now"] = now_epoch()
        else:
            self.require_lease(current)
            condition += " AND #lease_until > :now"
            values[":now"] = now_epoch()

        try:
            self.table.put_item(
                Item=updated,
                ConditionExpression=condition,
                ExpressionAttributeNames=names,
                ExpressionAttributeValues=values,
            )
        except ClientError as error:
            if error.response["Error"]["Code"] == ("ConditionalCheckFailedException"):
                raise ValueError("Bronze execution ownership lost") from None
            raise

    def require_lease(self, item):
        if (
            item["status"] != "IN_PROGRESS"
            or item["owner_token"] != self.owner
            or item["lease_until"] <= now_epoch()
        ):
            raise ValueError("Bronze lease lost")

    def renew(self, item):
        self.require_lease(item)
        updated = {
            **item,
            "lease_until": now_epoch() + LEASE_SECONDS,
        }
        self.replace(item, updated)
        return updated

    def complete(self, item, manifest):
        self.require_lease(item)
        validate_sha256(manifest["manifest_sha256"])
        validate_version_id(manifest["manifest_version_id"])

        expected_key = (
            f"bronze/incremental/lote={self.number}/runs/{self.owner}/_published.json"
        )

        if manifest["manifest_key"] != expected_key:
            raise ValueError("Unexpected Bronze manifest key")

        updated = {
            **item,
            "status": "PUBLISHED",
            "manifest_key": manifest["manifest_key"],
            "manifest_version_id": manifest["manifest_version_id"],
            "manifest_sha256": manifest["manifest_sha256"],
            "published_at": datetime.now(UTC).isoformat(),
        }

        del updated["owner_token"]
        del updated["lease_until"]

        self.replace(item, updated)
        return updated

    def fail(self, item, *, retryable):
        self.require_lease(item)
        updated = {
            **item,
            "status": "FAILED_RETRYABLE" if retryable else "BLOCKED",
        }
        self.replace(item, updated)
        return updated
