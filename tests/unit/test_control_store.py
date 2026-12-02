"""Offline DynamoDB request contract tests."""

import boto3
import pytest
from botocore.stub import Stubber

from pipelines.common.control_store import ControlStore


@pytest.fixture
def client():
    return boto3.client(
        "dynamodb",
        region_name="us-east-2",
        aws_access_key_id="testing",
        aws_secret_access_key="testing",
    )


@pytest.fixture
def store(client):
    return ControlStore(client, "silver-test-control")


def test_transactional_read(client, store):
    expected = {
        "TransactItems": [
            {
                "Get": {
                    "TableName": "silver-test-control",
                    "Key": {
                        "pipeline_id": {"S": "ceiba-retail"},
                        "record_id": {"S": "LOCK"},
                    },
                }
            },
            {
                "Get": {
                    "TableName": "silver-test-control",
                    "Key": {
                        "pipeline_id": {"S": "ceiba-retail"},
                        "record_id": {"S": "CURRENT"},
                    },
                }
            },
        ]
    }

    response = {
        "Responses": [
            {
                "Item": {
                    "pipeline_id": {"S": "ceiba-retail"},
                    "record_id": {"S": "LOCK"},
                    "fencing_token": {"N": "1"},
                }
            },
            {},
        ]
    }

    with Stubber(client) as stub:
        stub.add_response(
            "transact_get_items",
            response,
            expected,
        )

        result = store.read("LOCK", "CURRENT")

        assert result["LOCK"]["fencing_token"] == 1
        assert result["CURRENT"] is None

        stub.assert_no_pending_responses()


def test_conditional_transaction(client, store):
    operations = [
        store.check("CURRENT", None),
        store.replace(
            "LOCK",
            None,
            {
                "fencing_token": 1,
                "lease_until": 1000,
            },
        ),
    ]

    assert (
        operations[0]["ConditionCheck"]["ConditionExpression"]
        == "attribute_not_exists(#pk)"
    )

    assert operations[1]["Put"]["Item"]["fencing_token"] == {"N": "1"}

    token = "a" * 32

    with Stubber(client) as stub:
        stub.add_response(
            "transact_write_items",
            {},
            {
                "TransactItems": operations,
                "ClientRequestToken": token,
            },
        )

        store.commit(operations, request_token=token)

        stub.assert_no_pending_responses()


def test_existing_record_requires_revision(store):
    with pytest.raises(ValueError, match="revision"):
        store.condition({"status": "IN_PROGRESS"})


def test_existing_record_condition(store):
    condition = store.condition({"revision": "previous"})

    assert condition["ConditionExpression"] == "#revision = :revision"

    assert condition["ExpressionAttributeValues"] == {
        ":revision": {"S": "previous"},
    }


def test_duplicate_read_rejected(store):
    with pytest.raises(ValueError):
        store.read("LOCK", "LOCK")


def test_empty_transaction_rejected(store):
    with pytest.raises(ValueError):
        store.commit([], request_token="a" * 32)
