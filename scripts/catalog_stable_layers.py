"""Expose verified publications through stable Silver and Gold databases."""

import re
from copy import deepcopy

from scripts.catalog_silver_gold_athena import matches_definition


MANAGER = "ceiba_stable_catalog_v1"


def stable_definitions(plan, prefix):
    databases = {
        f"{prefix}_silver": {},
        f"{prefix}_gold": {},
    }

    for name, definition in plan["tables"].items():
        table = deepcopy(definition)

        if name.startswith("silver_"):
            database = f"{prefix}_silver"
            target = name.removeprefix("silver_")
        elif name.startswith(("dim_", "fact_")):
            database = f"{prefix}_gold"
            target = name
        else:
            raise ValueError(f"Unexpected catalog table: {name}")

        table["Name"] = target

        table["Parameters"].update({
            "ceiba_managed_by": MANAGER,
            "ceiba_publication": plan["digest"],
            "ceiba_source_database": plan["database"],
        })

        if target in databases[database]:
            raise ValueError(f"Duplicate table: {target}")

        databases[database][target] = table

    if (
        len(databases[f"{prefix}_silver"]) != 17
        or len(databases[f"{prefix}_gold"]) != 12
    ):
        raise ValueError("Unexpected stable catalog inventory")

    return databases


def read_tables(glue, owner, database):
    tables = {}

    for page in glue.get_paginator("get_tables").paginate(
        CatalogId=owner,
        DatabaseName=database,
    ):
        for table in page["TableList"]:
            tables[table["Name"]] = table

    return tables


def managed(table):
    params = table.get("Parameters", {})

    return (
        params.get("ceiba_managed_by") == MANAGER
        and re.fullmatch(
            r"[0-9a-f]{64}",
            params.get("ceiba_publication", ""),
        ) is not None
        and params.get("ceiba_source_database") ==
        "ceiba_analitica_" + params["ceiba_publication"][:24]
    )


def equivalent(actual, desired):
    return (
        matches_definition(actual, desired)
        and actual.get("Parameters", {}) ==
        desired["Parameters"]
    )


def preview_stable(glue, owner, plan, prefix):
    desired = stable_definitions(plan, prefix)
    actions = []

    for database, definitions in desired.items():
        metadata = glue.get_database(
            CatalogId=owner,
            Name=database,
        )["Database"]

        if metadata.get(
            "CreateTableDefaultPermissions", []
        ) != []:
            raise ValueError(
                f"Unsafe default permissions: {database}"
            )

        existing = read_tables(glue, owner, database)

        unexpected = existing.keys() - definitions.keys()

        if unexpected:
            raise ValueError(
                f"Unexpected tables in {database}: "
                f"{sorted(unexpected)}"
            )

        for name, target in definitions.items():
            current = existing.get(name)

            if current is None:
                action = "CREATE"
            elif not managed(current):
                raise ValueError(
                    f"Unmanaged table: {database}.{name}"
                )
            elif equivalent(current, target):
                action = "UNCHANGED"
            else:
                action = "UPDATE"

            actions.append({
                "database": database,
                "table": name,
                "action": action,
                "definition": target,
            })

    return actions


def verify_stable(glue, owner, plan, prefix):
    for database, definitions in stable_definitions(
        plan, prefix
    ).items():
        existing = read_tables(glue, owner, database)

        if existing.keys() != definitions.keys():
            raise ValueError(
                f"Stable inventory differs: {database}"
            )

        for name, target in definitions.items():
            if not equivalent(existing[name], target):
                raise ValueError(
                    f"Stable definition differs: {database}.{name}"
                )


def publish_stable(glue, owner, plan, prefix, verify):
    verify()

    actions = preview_stable(
        glue, owner, plan, prefix
    )

    for item in actions:
        database = item["database"]
        name = item["table"]
        target = item["definition"]

        if item["action"] == "UNCHANGED":
            continue

        verify()

        if item["action"] == "CREATE":
            glue.create_table(
                CatalogId=owner,
                DatabaseName=database,
                TableInput=target,
            )

        elif item["action"] == "UPDATE":
            current = glue.get_table(
                CatalogId=owner,
                DatabaseName=database,
                Name=name,
            )["Table"]

            if not managed(current):
                raise ValueError(
                    f"Ownership changed: {database}.{name}"
                )

            version = current.get("VersionId")

            if not version:
                raise ValueError(
                    f"Missing table version: {database}.{name}"
                )

            glue.update_table(
                CatalogId=owner,
                DatabaseName=database,
                TableInput=target,
                VersionId=version,
                SkipArchive=False,
            )

    verify_stable(glue, owner, plan, prefix)
    verify()

    return actions
