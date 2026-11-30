import argparse
import copy
import json
import os
from pathlib import Path

import boto3
from dotenv import load_dotenv


def main():
    parser = argparse.ArgumentParser()

    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--execute", action="store_true")

    args = parser.parse_args()

    load_dotenv(".env", interpolate=False)

    contract_path = Path("pipelines/ingestion/schemas/landing_contract.json")

    contract = json.loads(contract_path.read_text(encoding="utf-8"))

    session = boto3.Session(
        profile_name=os.environ["AWS_PROFILE"],
        region_name=os.environ["AWS_REGION"],
    )

    glue = session.client("glue")

    database = os.environ["GLUE_DATABASE"]
    bucket = os.environ["S3_LAKEHOUSE_BUCKET"]

    assert len(contract["sources"]) == 17

    crawler = glue.get_crawler(Name="ceiba-retail-lakehouse-dev-landing-crawler")[
        "Crawler"
    ]

    assert crawler["State"] == "READY"

    table_input_fields = set(
        glue.meta.service_model.operation_model("UpdateTable")
        .input_shape.members["TableInput"]
        .members
    )

    changes = []

    for source, schema in sorted(contract["sources"].items()):
        name = schema["glue_table"]

        table = glue.get_table(
            DatabaseName=database,
            Name=name,
        )["Table"]

        storage = table["StorageDescriptor"]

        expected_location = f"s3://{bucket}/landing/fuente={source}"

        assert storage["Location"].rstrip("/") == (expected_location)

        assert len(storage["Columns"]) == len(schema["columns"])

        assert [p["Name"] for p in table["PartitionKeys"]] == ["fecha_ingesta"]

        table_input = {
            key: copy.deepcopy(value)
            for key, value in table.items()
            if key in table_input_fields
        }

        new_storage = table_input["StorageDescriptor"]

        new_storage["Columns"] = [
            {
                "Name": column["name"],
                "Type": column["type"],
            }
            for column in schema["columns"]
        ]

        new_storage["SerdeInfo"] = {
            "SerializationLibrary": ("org.apache.hadoop.hive.serde2.OpenCSVSerde"),
            "Parameters": {
                "separatorChar": ",",
                "quoteChar": '"',
                "escapeChar": '"',
            },
        }

        parameters = table_input.setdefault("Parameters", {})

        parameters["classification"] = "csv"
        parameters["skip.header.line.count"] = "1"

        partitions = []

        for page in glue.get_paginator("get_partitions").paginate(
            DatabaseName=database,
            TableName=name,
        ):
            partitions.extend(page["Partitions"])

        assert len(partitions) == 1

        partition = partitions[0]

        assert partition["Values"] == [contract["partition_value"]]

        partition_storage = copy.deepcopy(partition["StorageDescriptor"])

        assert partition_storage["Location"].rstrip("/") == (
            f"{expected_location}/fecha_ingesta={contract['partition_value']}"
        )

        partition_storage["Columns"] = copy.deepcopy(new_storage["Columns"])

        partition_storage["SerdeInfo"] = copy.deepcopy(new_storage["SerdeInfo"])

        partition_parameters = copy.deepcopy(partition.get("Parameters", {}))

        partition_parameters["skip.header.line.count"] = "1"

        partition_input = {
            "Values": partition["Values"],
            "StorageDescriptor": partition_storage,
            "Parameters": partition_parameters,
        }

        changes.append((name, table_input, partition_input))

        print(f"\n===== {name} =====")
        print("Columns:", len(schema["columns"]))
        print("Target types: string")
        print("Target SerDe: OpenCSVSerde")
        print("Skip header: 1")
        print("Partition:", partition["Values"])
        print("Location preserved: YES")

    assert len(changes) == 17

    print("\nTables validated:", len(changes))
    print("Partitions validated:", len(changes))

    if args.dry_run:
        print("SUCCESS: Dry run completed. No AWS changes.")
        return

    for name, table_input, partition_input in changes:
        glue.update_table(
            DatabaseName=database,
            TableInput=table_input,
            SkipArchive=False,
        )

        glue.update_partition(
            DatabaseName=database,
            TableName=name,
            PartitionValueList=partition_input["Values"],
            PartitionInput=partition_input,
        )

        print("UPDATED:", name)

    print("SUCCESS: Landing catalog updated.")


if __name__ == "__main__":
    main()
