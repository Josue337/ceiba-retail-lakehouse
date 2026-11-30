"""Catalog published Bronze Parquet and reconcile physical counts in Athena.

Run only after every source has a verified _published.json marker. This script
creates Glue Catalog tables through Athena; it does not alter Terraform or IAM.
"""

import argparse
import json
import re
import time
from pathlib import Path

import boto3

ROOT = Path(__file__).parents[1]
CONTRACT = ROOT / "pipelines/ingestion/schemas/landing_contract.json"
SCHEMA = ROOT / "pipelines/bronze/historical_schema.json"
TECHNICAL_FIELDS = (
    ("_hash_registro", "string"),
    ("_origen", "string"),
    ("_fuente", "string"),
    ("_lote", "string"),
    ("_fecha_ingesta", "date"),
)


def identifier(value):
    if not re.fullmatch(r"[a-z_][a-z0-9_]*", value):
        raise ValueError(f"Invalid catalog identifier: {value}")
    # Athena's Hive DDL accepts bare database/table names and requires quoting
    # only for technical columns beginning with an underscore.
    return f"`{value}`" if value.startswith("_") else value


def columns_for_source(name, spec, historical_schema):
    if name in historical_schema:
        fields = [
            (field["name"], field["spark_type"])
            for field in historical_schema[name]["fields"]
        ]
    else:
        fields = [(column["name"], "string") for column in spec["columns"]]
    if [name for name, _ in fields] != [c["name"] for c in spec["columns"]]:
        raise ValueError(f"Schema differs from Landing contract: {name}")
    return fields + list(TECHNICAL_FIELDS)


def create_table_sql(database, bucket, name, spec, historical_schema):
    columns = columns_for_source(name, spec, historical_schema)
    declarations = ", ".join(
        f"{identifier(column)} {data_type}" for column, data_type in columns
    )
    if not re.fullmatch(r"[a-z0-9-]+", bucket):
        raise ValueError("Invalid bucket")
    location = f"s3://{bucket}/bronze/fuente={name}/lote={spec['batch_id']}/"
    return (
        "CREATE EXTERNAL TABLE IF NOT EXISTS "
        f"{identifier(database)}.{identifier(name)} "
        f"({declarations}) STORED AS PARQUET LOCATION '{location}'"
    )


def execute(athena, sql, workgroup, output_location, timeout=120):
    run_id = athena.start_query_execution(
        QueryString=sql,
        WorkGroup=workgroup,
        ResultConfiguration={"OutputLocation": output_location},
    )["QueryExecutionId"]
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status = athena.get_query_execution(QueryExecutionId=run_id)["QueryExecution"][
            "Status"
        ]
        if status["State"] == "SUCCEEDED":
            return run_id
        if status["State"] in {"FAILED", "CANCELLED"}:
            raise RuntimeError(f"Athena {run_id}: {status.get('StateChangeReason')}")
        time.sleep(2)
    raise TimeoutError(f"Athena query still running: {run_id}")


def count_result(athena, run_id):
    rows = athena.get_query_results(QueryExecutionId=run_id)["ResultSet"]["Rows"]
    if len(rows) != 2:
        raise ValueError(f"Unexpected count result: {run_id}")
    return int(rows[1]["Data"][0]["VarCharValue"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bucket", required=True)
    parser.add_argument("--database", required=True)
    parser.add_argument("--workgroup", default="primary")
    parser.add_argument("--region", default="us-east-2")
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
    historical_schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    athena = boto3.client("athena", region_name=args.region)
    output_location = f"s3://{args.bucket}/athena-results/"
    report = {"database": args.database, "sources": {}, "total_rows": 0}
    for name, spec in sorted(contract["sources"].items()):
        ddl = create_table_sql(
            args.database, args.bucket, name, spec, historical_schema
        )
        ddl_id = execute(athena, ddl, args.workgroup, output_location)
        query = (
            "SELECT count(*) AS filas FROM "
            f"{identifier(args.database)}.{identifier(name)}"
        )
        count_id = execute(athena, query, args.workgroup, output_location)
        rows = count_result(athena, count_id)
        report["sources"][name] = {
            "actual_rows": rows,
            "expected_rows": spec["expected_records"],
            "ddl_query_id": ddl_id,
            "count_query_id": count_id,
        }
        report["total_rows"] += rows
        args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(f"{name}: {rows}/{spec['expected_records']}", flush=True)
        if rows != spec["expected_records"]:
            raise ValueError(f"Athena count mismatch: {name}")
    if report["total_rows"] != contract["total_records"]:
        raise ValueError("Athena total count mismatch")
    report["status"] = "reconciled"
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Total: {report['total_rows']}", flush=True)


if __name__ == "__main__":
    main()
