"""Register one verified Silver and Gold release in the Athena Glue catalog."""

import argparse
import hashlib
import json
import re
from dataclasses import replace
from pathlib import Path

import boto3

from pipelines.common.control_store import ControlStore
from pipelines.common.glue_runtime import RuntimeConfig
from pipelines.gold.distributed_execution import read_silver, require_versioned_bucket
from pipelines.gold.materialization import (
    PHYSICAL_VERSION,
    fields,
    run_prefix,
    verify_physical,
)
from pipelines.gold.publication_manifest import read_gold, read_version
from pipelines.silver.execution import canonical_json
from pipelines.silver.s3_outputs import inventory_objects
from scripts.catalog_bronze_athena import identifier

SPARK_TYPES = {
    "byte": "tinyint",
    "short": "smallint",
    "integer": "int",
    "long": "bigint",
}
HIVE_PARQUET = "org.apache.hadoop.hive.ql.io.parquet"


def athena_type(data_type):
    mapped = SPARK_TYPES.get(data_type, data_type) if isinstance(data_type, str) else ""
    if mapped in {
        "boolean",
        "tinyint",
        "smallint",
        "int",
        "bigint",
        "float",
        "double",
        "string",
        "binary",
        "date",
        "timestamp",
    }:
        return mapped
    match = re.fullmatch(r"decimal\(([0-9]+),([0-9]+)\)", mapped)
    if match and 0 <= int(match[2]) <= int(match[1]) <= 38:
        return mapped
    raise ValueError("Unsupported Spark type for Athena")


def table_definition(name, report, location):
    identifier(name)
    columns = []
    for column, data_type in fields(report["schema"]):
        identifier(column)
        columns.append({"Name": column, "Type": athena_type(data_type)})
    if len({column["Name"] for column in columns}) != len(columns):
        raise ValueError("Duplicate catalog column")
    return {
        "Name": name,
        "TableType": "EXTERNAL_TABLE",
        "PartitionKeys": [],
        "Parameters": {"EXTERNAL": "TRUE", "classification": "parquet"},
        "StorageDescriptor": {
            "Columns": columns,
            "Location": location,
            "InputFormat": f"{HIVE_PARQUET}.MapredParquetInputFormat",
            "OutputFormat": f"{HIVE_PARQUET}.MapredParquetOutputFormat",
            "SerdeInfo": {
                "SerializationLibrary": f"{HIVE_PARQUET}.serde.ParquetHiveSerDe"
            },
        },
    }


def build_plan(
    s3, config, silver_store, gold_store, silver_ref, gold_ref, supplemental
):
    require_versioned_bucket(s3, config)
    scoped = replace(config, **silver_ref)
    _, silver = read_silver(s3, scoped, silver_store, silver_ref)
    _, original = read_gold(s3, config, gold_store, gold_ref)
    gold = original
    if original["schema_version"] != PHYSICAL_VERSION:
        from pipelines.gold.backfill import backfill_key, validate_backfill

        if supplemental is None or supplemental["manifest_key"] != backfill_key(
            original
        ):
            raise ValueError(
                "The approved legacy Gold requires its exact backfill reference"
            )
        gold = read_version(s3, config, supplemental)
        validate_backfill(gold, original, gold_ref)
    elif supplemental is not None:
        raise ValueError("Unexpected backfill reference")
    if (
        gold["silver_reference"] != silver_ref
        or gold["silver_generation"] != silver["generation"]
        or gold["silver_fingerprint"] != silver["fingerprint"]
    ):
        raise ValueError("Gold and Silver publications differ")
    verify_physical(s3, config, gold)

    silver_path = silver_ref["manifest_key"].removesuffix("_published.json")
    gold_path = run_prefix(gold["execution_id"]) + "data/"
    tables = {}
    for report in silver["tables"]:
        path = silver_path + f"{report['group']}/{report['table']}/"
        if inventory_objects(s3, config, path) != sorted(
            report["objects"], key=lambda entry: entry["key"]
        ):
            raise ValueError("Current Silver objects differ from the publication")
        name = f"silver_{report['table']}"
        if name in tables:
            raise ValueError("Duplicate Silver catalog name")
        tables[name] = table_definition(name, report, f"s3://{config.bucket}/{path}")
    for report in gold["tables"]:
        name = report["table"]
        tables[name] = table_definition(
            name, report, f"s3://{config.bucket}/{gold_path}{name}/"
        )
    refs = {"silver": silver_ref, "gold": gold_ref, "backfill": supplemental}
    digest = hashlib.sha256(canonical_json(refs)).hexdigest()
    return {
        "database": f"ceiba_analitica_{digest[:24]}",
        "digest": digest,
        "references": refs,
        "tables": tables,
        "sealed_paths": [silver_path, gold_path],
        "rows": {
            **{
                f"silver_{report['table']}": report["rows"]
                for report in silver["tables"]
            },
            **gold["row_counts"],
        },
    }


def verify_seals(s3, config, plan):
    response = s3.get_bucket_policy(
        Bucket=config.bucket, ExpectedBucketOwner=config.bucket_owner
    )
    statements = json.loads(response["Policy"])["Statement"]
    required = {
        f"arn:aws:s3:::{config.bucket}/{path}*" for path in plan["sealed_paths"]
    }
    for statement in statements:
        if (
            statement.get("Sid") == "SealAthenaPublicationPaths"
            and statement.get("Effect") == "Deny"
            and statement.get("Principal") in ("*", {"AWS": "*"})
            and "Condition" not in statement
            and set(statement["Action"])
            == {
                "s3:PutObject",
                "s3:DeleteObject",
                "s3:DeleteObjectVersion",
            }
            and required
            <= set(
                [statement["Resource"]]
                if isinstance(statement["Resource"], str)
                else statement["Resource"]
            )
        ):
            return
    raise ValueError(
        "The approved Athena locations must be sealed in the bucket policy"
    )


def matches_definition(actual, expected):
    descriptor = actual["StorageDescriptor"]
    target = expected["StorageDescriptor"]
    return (
        all(
            actual.get(key, []) == expected[key]
            for key in ("Name", "TableType", "PartitionKeys")
        )
        and all(
            descriptor.get(key) == target[key]
            for key in (
                "Columns",
                "Location",
                "InputFormat",
                "OutputFormat",
            )
        )
        and not descriptor.get("AdditionalLocations")
        and descriptor["SerdeInfo"]["SerializationLibrary"]
        == target["SerdeInfo"]["SerializationLibrary"]
        and not actual.get("TargetTable")
        and actual.get("Parameters", {}).get("classification") == "parquet"
        and actual.get("Parameters", {}).get("EXTERNAL") == "TRUE"
        and not descriptor.get("Parameters")
        and not descriptor["SerdeInfo"].get("Parameters")
    )


def verify_catalog(glue, owner, plan, *, ready_required=True):
    """Verify the exact catalog definitions and optionally require readiness."""
    name = plan["database"]
    common = {"CatalogId": owner}
    if ready_required and glue.get_database(**common, Name=name)["Database"][
        "Parameters"
    ] != {"ceiba_publication": plan["digest"], "ceiba_status": "ready"}:
        raise ValueError("Catalog publication status differs")
    existing = {}
    for page in glue.get_paginator("get_tables").paginate(**common, DatabaseName=name):
        for table in page["TableList"]:
            existing[table["Name"]] = table
    if existing.keys() != plan["tables"].keys() or any(
        not matches_definition(existing[key], desired)
        for key, desired in plan["tables"].items()
    ):
        raise ValueError("Incomplete or conflicting Glue tables")


def publish_catalog(glue, owner, plan, verify):
    name = plan["database"]
    params = {"ceiba_publication": plan["digest"], "ceiba_status": "staging"}
    database = {"Name": name, "Parameters": params, "CreateTableDefaultPermissions": []}
    common = {"CatalogId": owner}
    verify()
    try:
        glue.create_database(**common, DatabaseInput=database)
    except glue.exceptions.AlreadyExistsException:
        pass
    actual = glue.get_database(**common, Name=name)["Database"]["Parameters"]
    if actual not in (params, {**params, "ceiba_status": "ready"}):
        raise ValueError("Conflicting catalog database")

    for table in plan["tables"].values():
        try:
            glue.create_table(**common, DatabaseName=name, TableInput=table)
        except glue.exceptions.AlreadyExistsException:
            pass

    verify_catalog(glue, owner, plan, ready_required=False)
    verify()
    ready = {**params, "ceiba_status": "ready"}
    if actual != ready:
        glue.update_database(
            **common, Name=name, DatabaseInput={**database, "Parameters": ready}
        )
    if glue.get_database(**common, Name=name)["Database"]["Parameters"] != ready:
        raise ValueError("Catalog publication status differs")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("bucket", "bucket-owner", "silver-control-table", "gold-control-table"):
        parser.add_argument(f"--{arg}", required=True)
    for arg in ("silver-reference", "gold-reference", "backfill-reference"):
        parser.add_argument(f"--{arg}", type=Path, required=arg != "backfill-reference")
    parser.add_argument("--apply", action="store_true", help="Update Glue Data Catalog")
    parser.add_argument(
        "--stable-layers",
        action="store_true",
        help="Expose verified release in stable Silver and Gold databases",
    )
    args = parser.parse_args()
    if (
        not re.fullmatch(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]", args.bucket)
        or not re.fullmatch(r"[0-9]{12}", args.bucket_owner)
        or args.silver_control_table == args.gold_control_table
    ):
        parser.error("Invalid bucket, owner or control tables")
    refs = [
        json.loads(path.read_text(encoding="utf-8")) if path else None
        for path in (
            args.silver_reference,
            args.gold_reference,
            args.backfill_reference,
        )
    ]
    config = RuntimeConfig(
        "gold",
        "",
        args.bucket,
        args.bucket_owner,
        "",
        args.gold_control_table,
        "",
        "",
        "",
        "",
    )
    session = boto3.session.Session(region_name="us-east-2")
    s3 = session.client("s3")
    ddb = session.client("dynamodb")
    silver = ControlStore(ddb, args.silver_control_table)
    gold = ControlStore(ddb, args.gold_control_table, stage="gold")
    plan = build_plan(s3, config, silver, gold, *refs)
    if args.apply:

        def verify():
            verify_seals(s3, config, plan)
            if build_plan(s3, config, silver, gold, *refs) != plan:
                raise ValueError("Publication changed during cataloging")

        publish_catalog(session.client("glue"), config.bucket_owner, plan, verify)
    if args.stable_layers:
        from scripts.catalog_stable_layers import (
            preview_stable,
            publish_stable,
            verify_stable,
        )

        glue = session.client("glue")
        prefix = config.bucket.removesuffix(
            "-" + config.bucket_owner
        ).replace("-", "_")

        def verify_stable_source():
            verify_seals(s3, config, plan)

            if build_plan(
                s3, config, silver, gold, *refs
            ) != plan:
                raise ValueError(
                    "Publication changed during stable cataloging"
                )

            verify_catalog(
                glue, config.bucket_owner, plan
            )

        verify_stable_source()

        actions = preview_stable(
            glue, config.bucket_owner, plan, prefix
        )

        if args.apply:
            publish_stable(
                glue,
                config.bucket_owner,
                plan,
                prefix,
                verify_stable_source,
            )

            verify_stable(
                glue, config.bucket_owner, plan, prefix
            )

        plan = {
            **plan,
            "stable_catalog": {
                "prefix": prefix,
                "status": "ready" if args.apply else "preview",
                "actions": actions,
            },
        }

    print(
        json.dumps({**plan, "status": "ready" if args.apply else "preview"}, indent=2)
    )


if __name__ == "__main__":
    main()
