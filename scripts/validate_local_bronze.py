"""Reconcile Parquet against independent PostgreSQL counts and monetary sums."""

import argparse
import json
from decimal import Decimal
from pathlib import Path

from pyspark.sql import SparkSession
from pyspark.sql import functions as F


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bronze", type=Path, required=True)
    parser.add_argument("--control", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    controls = json.loads(args.control.read_text())
    contracts = json.loads(
        (
            Path(__file__).parents[1] / "pipelines/bronze/historical_schema.json"
        ).read_text()
    )
    spark = SparkSession.builder.appName("ceiba-reconcile").getOrCreate()
    spark.sparkContext.setLogLevel("ERROR")
    spark.conf.set("spark.sql.session.timeZone", "UTC")
    report = {"spark": spark.version, "tables": {}, "sums": {}}
    try:
        for table, expected in controls["counts"].items():
            directory = args.bronze / f"fuente={table}" / "lote=historical"
            df = spark.read.parquet(str(directory)).cache()
            try:
                actual = df.count()
                if actual != expected:
                    raise ValueError(f"Count mismatch: {table}")
                for field in contracts[table]["fields"]:
                    if df.schema[field["name"]].dataType.simpleString() != {
                        "smallint": "smallint",
                        "bigint": "bigint",
                    }.get(field["spark_type"], field["spark_type"]):
                        raise ValueError(f"Type mismatch: {table}.{field['name']}")
                required = [
                    "_origen",
                    "_fuente",
                    "_lote",
                    "_fecha_ingesta",
                    "_hash_registro",
                ]
                if (
                    df.filter(
                        F.greatest(*[F.col(c).isNull().cast("int") for c in required])
                        > 0
                    )
                    .limit(1)
                    .count()
                ):
                    raise ValueError(f"Null metadata: {table}")
                keys = contracts[table]["business_key"]
                if df.select(*keys).distinct().count() != actual:
                    raise ValueError(f"Historical business key duplicates: {table}")
                for key, expected_sum in controls["sums"].items():
                    source_table, column = key.split(".")
                    if source_table == table:
                        total = df.agg(F.sum(column)).first()[0]
                        if total != Decimal(expected_sum):
                            raise ValueError(f"Decimal sum mismatch: {key}")
                        report["sums"][key] = str(total)
                report["tables"][table] = {
                    "postgres_rows": expected,
                    "parquet_rows": actual,
                }
                print(table, actual, "validated", flush=True)
            finally:
                df.unpersist()
        report["total_rows"] = sum(c["parquet_rows"] for c in report["tables"].values())
        report["status"] = "passed"
        args.report.write_text(json.dumps(report, indent=2) + "\n")
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
