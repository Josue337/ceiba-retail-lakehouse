from copy import deepcopy
from collections import Counter

import pytest

from scripts.catalog_stable_layers import (
    stable_definitions,
    preview_stable,
    verify_stable,
    publish_stable,
)

PREFIX = "ceiba_retail_lakehouse_dev"
OWNER = "123456789012"

SILVER = f"{PREFIX}_silver"
GOLD = f"{PREFIX}_gold"


def make_plan(generation=1):
    digest = str(generation) * 64
    names = (
        [f"silver_table_{i}" for i in range(17)]
        + [f"dim_table_{i}" for i in range(8)]
        + [f"fact_table_{i}" for i in range(4)]
    )

    tables = {}

    for name in names:
        tables[name] = {
            "Name": name,
            "TableType": "EXTERNAL_TABLE",
            "PartitionKeys": [],
            "Parameters": {
                "EXTERNAL": "TRUE",
                "classification": "parquet",
            },
            "StorageDescriptor": {
                "Columns": [
                    {"Name": "id", "Type": "bigint"}
                ],
                "Location": (
                    f"s3://synthetic-bucket/"
                    f"generation-{generation}/{name}/"
                ),
                "InputFormat": "parquet-input",
                "OutputFormat": "parquet-output",
                "SerdeInfo": {
                    "SerializationLibrary": "parquet-serde"
                },
            },
        }

    return {
        "database": f"ceiba_analitica_{digest[:24]}",
        "digest": digest,
        "tables": tables,
    }


class FakeGlue:

    def __init__(self):
        self.databases = {
            SILVER: {},
            GOLD: {},
        }
        self.creates = 0
        self.updates = 0
        self.fail_after = None

    def get_database(self, CatalogId, Name):
        if Name not in self.databases:
            raise ValueError("Unknown database")

        return {"Database": {"Name": Name}}

    def get_paginator(self, operation):
        assert operation == "get_tables"
        return self

    def paginate(self, CatalogId, DatabaseName):
        yield {
            "TableList": deepcopy(
                list(self.databases[DatabaseName].values())
            )
        }

    def get_table(self, CatalogId, DatabaseName, Name):
        return {
            "Table": deepcopy(
                self.databases[DatabaseName][Name]
            )
        }

    def create_table(
        self, CatalogId, DatabaseName, TableInput
    ):
        if self.fail_after == self.creates:
            raise RuntimeError("Simulated interruption")

        name = TableInput["Name"]

        assert name not in self.databases[DatabaseName]

        self.databases[DatabaseName][name] = {
            **deepcopy(TableInput),
            "VersionId": "1",
        }

        self.creates += 1

    def update_table(
        self,
        CatalogId,
        DatabaseName,
        TableInput,
        VersionId,
        SkipArchive,
    ):
        name = TableInput["Name"]
        current = self.databases[DatabaseName][name]

        assert current["VersionId"] == VersionId
        assert SkipArchive is False

        self.databases[DatabaseName][name] = {
            **deepcopy(TableInput),
            "VersionId": str(int(VersionId) + 1),
        }

        self.updates += 1


def publish(glue, plan):
    return publish_stable(
        glue, OWNER, plan, PREFIX, lambda: None
    )


def test_exact_inventory():
    result = stable_definitions(make_plan(), PREFIX)

    assert len(result[SILVER]) == 17
    assert len(result[GOLD]) == 12


def test_original_plan_preserved():
    plan = make_plan()
    original = deepcopy(plan)

    stable_definitions(plan, PREFIX)

    assert plan == original


def test_silver_names_and_locations():
    plan = make_plan()
    result = stable_definitions(plan, PREFIX)

    for name, definition in result[SILVER].items():
        assert not name.startswith("silver_")

        assert definition["StorageDescriptor"] == (
            plan["tables"][f"silver_{name}"]
            ["StorageDescriptor"]
        )


def test_gold_names_and_locations():
    plan = make_plan()
    result = stable_definitions(plan, PREFIX)

    for name, definition in result[GOLD].items():
        assert name.startswith(("dim_", "fact_"))

        assert definition["StorageDescriptor"] == (
            plan["tables"][name]["StorageDescriptor"]
        )


def test_preview_does_not_write():
    glue = FakeGlue()

    actions = preview_stable(
        glue, OWNER, make_plan(), PREFIX
    )

    assert len(actions) == 29

    assert Counter(
        item["action"] for item in actions
    ) == {"CREATE": 29}

    assert glue.creates == 0
    assert glue.updates == 0


def test_first_publication():
    glue = FakeGlue()
    plan = make_plan()

    publish(glue, plan)

    assert glue.creates == 29
    assert glue.updates == 0

    verify_stable(glue, OWNER, plan, PREFIX)


def test_idempotence():
    glue = FakeGlue()
    plan = make_plan()

    publish(glue, plan)
    actions = publish(glue, plan)

    assert all(
        item["action"] == "UNCHANGED"
        for item in actions
    )

    assert glue.creates == 29
    assert glue.updates == 0


def test_generation_two_update():
    glue = FakeGlue()

    publish(glue, make_plan(1))
    publish(glue, make_plan(2))

    assert glue.creates == 29
    assert glue.updates == 29

    verify_stable(
        glue, OWNER, make_plan(2), PREFIX
    )


def test_unmanaged_table_rejected():
    glue = FakeGlue()

    glue.databases[SILVER]["table_0"] = {
        "Name": "table_0",
        "Parameters": {},
    }

    with pytest.raises(ValueError, match="Unmanaged"):
        publish(glue, make_plan())

    assert glue.creates == 0
    assert glue.updates == 0


def test_unexpected_table_rejected():
    glue = FakeGlue()

    glue.databases[GOLD]["unknown_table"] = {
        "Name": "unknown_table"
    }

    with pytest.raises(ValueError, match="Unexpected"):
        publish(glue, make_plan())

    assert glue.creates == 0
    assert glue.updates == 0


def test_incomplete_publication_rejected():
    glue = FakeGlue()

    with pytest.raises(ValueError, match="inventory"):
        verify_stable(
            glue, OWNER, make_plan(), PREFIX
        )


def test_partial_publication_recovery():
    glue = FakeGlue()
    plan = make_plan()

    glue.fail_after = 10

    with pytest.raises(
        RuntimeError, match="interruption"
    ):
        publish(glue, plan)

    assert glue.creates == 10

    glue.fail_after = None

    actions = publish(glue, plan)

    assert Counter(
        item["action"] for item in actions
    ) == {
        "UNCHANGED": 10,
        "CREATE": 19,
    }

    assert glue.creates == 29

    verify_stable(glue, OWNER, plan, PREFIX)


def test_failed_source_validation_prevents_writes():
    glue = FakeGlue()

    def reject():
        raise ValueError("Source not verified")

    with pytest.raises(ValueError, match="not verified"):
        publish_stable(
            glue,
            OWNER,
            make_plan(),
            PREFIX,
            reject,
        )

    assert glue.creates == 0
    assert glue.updates == 0


def test_invalid_inventory_rejected():
    plan = make_plan()

    del plan["tables"]["silver_table_0"]

    with pytest.raises(ValueError, match="inventory"):
        stable_definitions(plan, PREFIX)



def test_unsafe_default_permissions_rejected():
    glue = FakeGlue()

    original = glue.get_database

    def unsafe(CatalogId, Name):
        response = original(CatalogId, Name)

        response["Database"]["CreateTableDefaultPermissions"] = [{
            "Principal": {
                "DataLakePrincipalIdentifier": "IAM_ALLOWED_PRINCIPALS"
            },
            "Permissions": ["ALL"],
        }]

        return response

    glue.get_database = unsafe

    with pytest.raises(ValueError, match="Unsafe default"):
        publish(glue, make_plan())

    assert glue.creates == 0
    assert glue.updates == 0
