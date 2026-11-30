"""Local historical CSV -> Bronze, using the inspected PostgreSQL schema.

Input contract: PostgreSQL COPY CSV HEADER, UTF-8, comma, double quote,
NULL represented by \\N, UTC timestamps. This local contract must be agreed
with the ingestion owner before AWS integration. No business deduplication.
"""

import argparse
import csv
import hashlib
import json
import re
import shutil
import uuid
from datetime import datetime
from importlib.resources import files
from pathlib import Path

from pyspark.sql import SparkSession
from pyspark.sql import functions as F
from pyspark.sql.types import StringType, StructField, StructType

CONTRACTS = json.loads(
    files("pipelines.bronze").joinpath("historical_schema.json").read_text()
)
VERSION = "historical-v1"


def sha256(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read_source(spark, source, table):
    """Reject reordered/missing/extra columns and invalid CSV widths."""
    fields = CONTRACTS[table]["fields"]
    names = [field["name"] for field in fields]
    with Path(source).open(encoding="utf-8", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        if next(reader, None) != names:
            raise ValueError(f"Unexpected CSV header: {table}")
        for index, row in enumerate(reader, 2):
            if len(row) != len(names):
                raise ValueError(f"Invalid CSV width: {table}, record {index}")
    schema = StructType([StructField(name, StringType(), True) for name in names])
    return (
        spark.read.schema(schema)
        .option("header", True)
        .option("mode", "FAILFAST")
        .option("multiLine", True)
        .option("escape", '"')
        .option("nullValue", "\\N")
        .option("emptyValue", "")
        .csv(str(source))
    )


def type_source(raw, table):
    """Validate before casting; never round money or silently replace with null."""
    fields = CONTRACTS[table]["fields"]
    checks, converted = [], []
    for field in fields:
        name, kind = field["name"], field["spark_type"]
        col = F.col(name)
        cast = col if kind == "string" else F.expr(f"try_cast(`{name}` as {kind})")
        bad = col.isNotNull() & cast.isNull()
        if not field["nullable"]:
            bad = bad | col.isNull()
        if kind.startswith("decimal"):
            scale = int(re.fullmatch(r"decimal\(\d+,(\d+)\)", kind)[1])
            # The source contract is plain fixed-point, not scientific notation.
            valid = col.rlike(r"^[+-]?\d+(\.\d+)?$")
            tail = F.substring(F.regexp_extract(col, r"\.(\d+)$", 1), scale + 1, 1000)
            bad = bad | (col.isNotNull() & (~valid | tail.rlike("[1-9]")))
        checks.append(F.sum(F.when(bad, 1).otherwise(0)).alias(name))
        converted.append(cast.alias(name))
    errors = {k: v for k, v in raw.agg(*checks).first().asDict().items() if v}
    if errors:
        # Counts and column names only: avoid printing source customer data.
        raise ValueError(f"Source conversion errors in {table}: {errors}")
    return raw.select(*converted)


def add_metadata(
    df,
    table,
    ingested_at,
    *,
    origin="neon",
    batch="historical",
    fields=None,
    ingestion_type="timestamp",
):
    if fields is None:
        fields = [f["name"] for f in CONTRACTS[table]["fields"]]
    payload = F.to_json(
        F.struct(*[F.col(n) for n in fields]), {"ignoreNullFields": "false"}
    )
    return (
        df.withColumn("_hash_registro", F.sha2(payload, 256))
        .withColumn("_origen", F.lit(origin))
        .withColumn("_fuente", F.lit(table))
        .withColumn("_lote", F.lit(batch))
        .withColumn("_fecha_ingesta", F.lit(ingested_at).cast(ingestion_type))
    )


def parquet_checksums(directory):
    return {p.name: sha256(p) for p in sorted(directory.glob("*.parquet"))}


def process_table(spark, source, output, table, ingested_at):
    """Publish a new local partition atomically; exact reruns are verified no-ops.

    Output is deliberately local-only. POSIX rename/locking is not an S3
    transaction protocol. S3 publication requires the ingestion contract.
    """
    if table not in CONTRACTS:
        raise ValueError("Unknown historical table")
    if "://" in str(source) or "://" in str(output):
        raise ValueError("Only local paths are supported by this publication protocol")
    stamp = datetime.fromisoformat(ingested_at)
    if stamp.utcoffset() is None:
        raise ValueError("Ingestion timestamp must include its UTC offset")
    source, output = Path(source).resolve(), Path(output).resolve()
    if source == output or output in source.parents or source.parent == output:
        raise ValueError("Input and output locations must be separate")
    if any("lote_03" in part.lower() for part in source.parts):
        raise ValueError("Batch 03 is reserved for the final demonstration")
    spark.conf.set("spark.sql.session.timeZone", "UTC")
    spark.conf.set("spark.sql.ansi.enabled", "true")
    target = output / f"fuente={table}" / "lote=historical"
    target.parent.mkdir(parents=True, exist_ok=True)
    lock = target.parent / ".historical.lock"
    lock.mkdir()  # Fail on concurrent execution, rather than race publication.
    stage = target.parent / f".staging-{uuid.uuid4().hex}"
    try:
        identity = {
            "version": VERSION,
            "source_sha256": sha256(source),
            "schema_sha256": sha256(Path(__file__).with_name("historical_schema.json")),
            "pipeline_sha256": sha256(Path(__file__)),
            "table": table,
            "ingested_at": stamp.isoformat(),
        }
        if target.exists():
            manifest = json.loads((target / "_manifest.json").read_text())
            if any(manifest.get(k) != v for k, v in identity.items()):
                raise ValueError(
                    f"Existing batch differs: {table}; no overwrite allowed"
                )
            if manifest["parquet_sha256"] != parquet_checksums(target):
                raise ValueError(f"Parquet integrity failure: {table}")
            return {**manifest, "status": "already_processed"}
        raw = read_source(spark, source, table).repartition(2).cache()
        try:
            count = raw.count()
            typed = type_source(raw, table)
            result = add_metadata(typed, table, stamp.isoformat())
            result.write.mode("errorifexists").parquet(str(stage))
            written = spark.read.parquet(str(stage)).count()
            if written != count or sha256(source) != identity["source_sha256"]:
                raise ValueError("Input changed or output row count differs")
            manifest = {
                **identity,
                "input_rows": count,
                "output_rows": written,
                "conversion_errors": 0,
                "parquet_sha256": parquet_checksums(stage),
            }
            (stage / "_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
            stage.rename(target)
            return {**manifest, "status": "processed"}
        finally:
            raw.unpersist()
    finally:
        if stage.exists():
            shutil.rmtree(stage)  # Only the unique staging directory created above.
        lock.rmdir()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--ingested-at", required=True)
    parser.add_argument("--table", choices=sorted(CONTRACTS))
    args = parser.parse_args()
    spark = SparkSession.builder.appName("ceiba-bronze-historical").getOrCreate()
    spark.sparkContext.setLogLevel("ERROR")
    try:
        for table in [args.table] if args.table else sorted(CONTRACTS):
            report = process_table(
                spark, args.input / f"{table}.csv", args.output, table, args.ingested_at
            )
            print(json.dumps(report), flush=True)
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
