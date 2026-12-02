"""Transactional storage primitives for publication control."""

from uuid import uuid4

from boto3.dynamodb.types import TypeDeserializer, TypeSerializer
from botocore.exceptions import (
    ConnectionClosedError,
    EndpointConnectionError,
    ReadTimeoutError,
)

PIPELINE_ID = "ceiba-retail"


class ControlStore:
    """Read and conditionally replace publication control records."""

    def __init__(self, client, table_name, *, stage="silver"):
        if stage not in {"silver", "gold"}:
            raise ValueError("Unsupported publication stage")
        self.pipeline_id = PIPELINE_ID if stage == "silver" else f"{PIPELINE_ID}-gold"
        self.client = client
        self.table_name = table_name
        self.serializer = TypeSerializer()
        self.deserializer = TypeDeserializer()

    def encode(self, item):
        return {name: self.serializer.serialize(value) for name, value in item.items()}

    def decode(self, item):
        return {
            name: self.deserializer.deserialize(value) for name, value in item.items()
        }

    def key(self, record_id):
        return self.encode(
            {
                "pipeline_id": self.pipeline_id,
                "record_id": record_id,
            }
        )

    def read(self, *record_ids):
        if not record_ids or len(set(record_ids)) != len(record_ids):
            raise ValueError("Invalid control record selection")

        response = self.client.transact_get_items(
            TransactItems=[
                {
                    "Get": {
                        "TableName": self.table_name,
                        "Key": self.key(record_id),
                    }
                }
                for record_id in record_ids
            ]
        )

        return {
            record_id: (self.decode(result["Item"]) if "Item" in result else None)
            for record_id, result in zip(
                record_ids,
                response["Responses"],
                strict=True,
            )
        }

    def condition(self, previous):
        if previous is None:
            return {
                "ConditionExpression": "attribute_not_exists(#pk)",
                "ExpressionAttributeNames": {
                    "#pk": "pipeline_id",
                },
            }

        revision = previous.get("revision")

        if not isinstance(revision, str) or not revision:
            raise ValueError("Missing control record revision")

        return {
            "ConditionExpression": "#revision = :revision",
            "ExpressionAttributeNames": {
                "#revision": "revision",
            },
            "ExpressionAttributeValues": self.encode({":revision": revision}),
        }

    def replace(self, record_id, previous, values):
        item = {
            **values,
            "pipeline_id": self.pipeline_id,
            "record_id": record_id,
            "revision": uuid4().hex,
        }

        return {
            "Put": {
                "TableName": self.table_name,
                "Item": self.encode(item),
                **self.condition(previous),
            }
        }

    def check(self, record_id, previous):
        return {
            "ConditionCheck": {
                "TableName": self.table_name,
                "Key": self.key(record_id),
                **self.condition(previous),
            }
        }

    def commit(self, operations, *, request_token):
        if not operations:
            raise ValueError("Empty control transaction")

        try:
            self.client.transact_write_items(
                TransactItems=operations,
                ClientRequestToken=request_token,
            )
        except (
            TimeoutError,
            ConnectionClosedError,
            EndpointConnectionError,
            ReadTimeoutError,
        ):
            if not self.confirm_writes(operations):
                raise

    def confirm_writes(self, operations):
        """Confirm exact written revisions after a lost response."""
        expected = {}

        for operation in operations:
            if "Put" not in operation:
                continue

            item = self.decode(operation["Put"]["Item"])

            expected[item["record_id"]] = item

        if not expected:
            return False

        observed = self.read(*expected)

        return all(observed[record_id] == item for record_id, item in expected.items())
