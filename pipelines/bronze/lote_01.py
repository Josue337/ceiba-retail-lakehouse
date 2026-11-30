"""Local Bronze conversion for the supplied July 2026 CSV files."""

import argparse
import csv
import json
import shutil
import uuid
from datetime import datetime
from pathlib import Path

from pyspark.sql import SparkSession
from pyspark.sql import functions as F
from pyspark.sql.types import StringType, StructField, StructType

from pipelines.bronze.historical import (
    CONTRACTS,
    parquet_checksums,
    sha256,
    type_source,
)

SOURCES = {
    "clientes.csv": "cliente",
    "facturas.csv": "factura",
    "detalle_factura.csv": "detalle_factura",
    "pagos_factura.csv": "pago_factura",
}
VERSION = "lote-01-v1"


def read_csv(spark, source, table):
    names = [field["name"] for field in CONTRACTS[table]["fields"]]
    with source.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        if next(reader, None) != names:
            raise ValueError(f"Unexpected header: {source.name}")
        for index, row in enumerate(reader, 2):
            if len(row) != len(names):
                raise ValueError(f"Invalid width: {source.name}, row {index}")
    schema = StructType([StructField(name, StringType(), True) for name in names])
    return (
        spark.read.schema(schema)
        .option("header", True)
        .option("mode", "FAILFAST")
        .option("nullValue", "")
        .option("emptyValue", "")
        .csv(str(source))
    )


def process(spark, source, output, table, ingested_at):
    stamp = datetime.fromisoformat(ingested_at)
    if stamp.utcoffset() is None:
        raise ValueError("Ingestion timestamp requires an offset")
    source, output = Path(source).resolve(), Path(output).resolve()
    if "lote_03" in (part.lower() for part in source.parts):
        raise ValueError("Batch 03 is reserved")
    if source.parent == output or output in source.parents or source in output.parents:
        raise ValueError("Input and output must be separate")
    spark.conf.set("spark.sql.session.timeZone", "UTC")
    spark.conf.set("spark.sql.ansi.enabled", "true")
    target = output / f"fuente={table}" / "lote=01"
    target.parent.mkdir(parents=True, exist_ok=True)
    lock = target.parent / ".01.lock"
    lock.mkdir()
    stage = target.parent / f".staging-{uuid.uuid4().hex}"
    try:
        contract = Path(__file__).with_name("historical_schema.json")
        identity = {
            "version": VERSION,
            "source_sha256": sha256(source),
            "schema_sha256": sha256(contract),
            "table": table,
            "ingested_at": stamp.isoformat(),
        }
        if target.exists():
            manifest = json.loads((target / "_manifest.json").read_text())
            if any(manifest.get(key) != value for key, value in identity.items()):
                raise ValueError(f"Existing batch differs: {table}")
            if manifest["parquet_sha256"] != parquet_checksums(target):
                raise ValueError(f"Parquet integrity failure: {table}")
            return {**manifest, "status": "already_processed"}
        raw = read_csv(spark, source, table).repartition(2).cache()
        try:
            count = raw.count()
            typed = type_source(raw, table)
            names = [field["name"] for field in CONTRACTS[table]["fields"]]
            payload = F.to_json(
                F.struct(*[F.col(name) for name in names]),
                {"ignoreNullFields": "false"},
            )
            result = (
                typed.withColumn("_hash_registro", F.sha2(payload, 256))
                .withColumn("_origen", F.lit("archivo"))
                .withColumn("_fuente", F.lit(table))
                .withColumn("_lote", F.lit("01"))
                .withColumn(
                    "_fecha_ingesta", F.lit(stamp.isoformat()).cast("timestamp")
                )
            )
            result.write.mode("errorifexists").parquet(str(stage))
            written = spark.read.parquet(str(stage)).count()
            if written != count or sha256(source) != identity["source_sha256"]:
                raise ValueError("Input changed or output count differs")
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
            shutil.rmtree(stage)
        lock.rmdir()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--ingested-at", required=True)
    args = parser.parse_args()
    spark = SparkSession.builder.appName("ceiba-bronze-01").getOrCreate()
    spark.sparkContext.setLogLevel("ERROR")
    try:
        for filename, table in SOURCES.items():
            print(
                json.dumps(
                    process(
                        spark,
                        args.input / filename,
                        args.output,
                        table,
                        args.ingested_at,
                    )
                ),
                flush=True,
            )
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
