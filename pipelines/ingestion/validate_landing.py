import json
import os
import time
from datetime import UTC, datetime
from pathlib import Path

import boto3
from dotenv import load_dotenv


def main():
    os.umask(0o077)
    load_dotenv(".env", interpolate=False)

    contract = json.loads(
        Path("pipelines/ingestion/schemas/landing_contract.json").read_text(
            encoding="utf-8"
        )
    )

    session = boto3.Session(
        profile_name=os.environ["AWS_PROFILE"],
        region_name=os.environ["AWS_REGION"],
    )

    athena = session.client("athena")
    database = os.environ["GLUE_DATABASE"]
    bucket = os.environ["S3_LAKEHOUSE_BUCKET"]

    expected = {
        source: schema["expected_records"]
        for source, schema in contract["sources"].items()
    }

    assert len(expected) == 17
    assert sum(expected.values()) == 3872647

    queries = []

    for source, schema in sorted(contract["sources"].items()):
        table = schema["glue_table"]
        partition = contract["partition_value"]

        queries.append(
            f"SELECT '{source}' AS source, "
            f"COUNT(*) AS records "
            f'FROM "{table}" '
            f"WHERE fecha_ingesta = '{partition}'"
        )

    query = "\nUNION ALL\n".join(queries)
    query += "\nORDER BY source"

    response = athena.start_query_execution(
        QueryString=query,
        QueryExecutionContext={
            "Database": database,
        },
        ResultConfiguration={
            "OutputLocation": (f"s3://{bucket}/athena-results/"),
            "EncryptionConfiguration": {
                "EncryptionOption": "SSE_S3",
            },
        },
        WorkGroup="primary",
    )

    query_id = response["QueryExecutionId"]

    print("Query ID:", query_id)

    for _ in range(120):
        execution = athena.get_query_execution(QueryExecutionId=query_id)[
            "QueryExecution"
        ]

        state = execution["Status"]["State"]

        print("State:", state)

        if state == "SUCCEEDED":
            break

        if state in {"FAILED", "CANCELLED"}:
            raise SystemExit(execution["Status"].get("StateChangeReason", state))

        time.sleep(2)

    else:
        athena.stop_query_execution(QueryExecutionId=query_id)
        raise SystemExit("Query timeout: cancellation requested.")

    result = athena.get_query_results(QueryExecutionId=query_id)

    rows = result["ResultSet"]["Rows"]

    actual = {
        row["Data"][0]["VarCharValue"]: int(row["Data"][1]["VarCharValue"])
        for row in rows[1:]
    }

    print("\n===== LANDING RECONCILIATION =====")

    assert set(actual) == set(expected)

    results = []

    for source in sorted(expected):
        difference = actual[source] - expected[source]

        status = "OK" if difference == 0 else "ERROR"

        print(
            f"{source:24} "
            f"expected={expected[source]:>9} "
            f"actual={actual[source]:>9} "
            f"diff={difference:>5} "
            f"{status}"
        )

        results.append(
            {
                "source": source,
                "expected": expected[source],
                "actual": actual[source],
                "difference": difference,
                "status": status,
            }
        )

    scanned = execution["Statistics"].get("DataScannedInBytes", 0)

    total_expected = sum(expected.values())
    total_actual = sum(actual.values())

    success = actual == expected

    report = {
        "status": "COMPLETED" if success else "FAILED",
        "validated_at": datetime.now(UTC).isoformat(),
        "query_id": query_id,
        "total_sources": len(actual),
        "total_expected": total_expected,
        "total_actual": total_actual,
        "total_difference": total_actual - total_expected,
        "bytes_scanned": scanned,
        "results": results,
    }

    data_dir = Path(os.environ["DATA_DIR"]).resolve()

    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")

    output = (
        data_dir / "staging/manifests" / f"athena_landing_validation_{timestamp}.json"
    )

    output.write_text(
        json.dumps(report, indent=2),
        encoding="utf-8",
    )

    print("\nTotal sources:", len(actual))
    print("Total expected:", total_expected)
    print("Total actual:", total_actual)
    print("Total difference:", total_actual - total_expected)
    print("Bytes scanned:", scanned)
    print("Validation report:", output)

    if not success:
        raise SystemExit("FAILED: Landing counts differ.")

    print("SUCCESS: All Landing counts reconciled.")


if __name__ == "__main__":
    main()
