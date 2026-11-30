"""Local Bronze conversion for August JSONL with independent child arrays."""

import argparse
import json
import shutil
import uuid
from datetime import datetime
from pathlib import Path

from pyspark.sql import SparkSession
from pyspark.sql import functions as F
from pyspark.sql.types import ArrayType, StringType, StructField, StructType

from pipelines.bronze.historical import (
    CONTRACTS,
    parquet_checksums,
    sha256,
    type_source,
)

VERSION = "lote-02-v1"
INVOICE_KEY = CONTRACTS["factura"]["business_key"]


def camel(name):
    first, *rest = name.split("_")
    return first + "".join(part.capitalize() for part in rest)


def string_schema(table, skip=()):
    return StructType(
        [
            StructField(camel(field["name"]), StringType(), True)
            for field in CONTRACTS[table]["fields"]
            if field["name"] not in skip
        ]
    )


CLIENT_SCHEMA = string_schema("cliente")
SALES_SCHEMA = StructType(
    list(string_schema("factura").fields)
    + [
        StructField(
            "detalle", ArrayType(string_schema("detalle_factura", INVOICE_KEY))
        ),
        StructField("pagos", ArrayType(string_schema("pago_factura", INVOICE_KEY))),
    ]
)


def check_jsonl(source, expected, children=None):
    """Reject malformed records or schema drift without exposing record values."""
    with source.open(encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, 1):

            def no_duplicate_pairs(pairs):
                result = {}
                for key, value in pairs:
                    if key in result:
                        raise ValueError("Duplicate JSON key")
                    result[key] = value
                return result

            try:
                row = json.loads(line, object_pairs_hook=no_duplicate_pairs)
            except (ValueError, json.JSONDecodeError) as error:
                raise ValueError(f"Invalid JSON at line {line_number}") from error
            if set(row) != expected:
                raise ValueError(f"Unexpected JSON fields at line {line_number}")
            for name, keys in (children or {}).items():
                if not isinstance(row[name], list):
                    raise ValueError(f"Expected array {name} at line {line_number}")
                if any(
                    not isinstance(item, dict) or set(item) != keys
                    for item in row[name]
                ):
                    raise ValueError(f"Unexpected {name} fields at line {line_number}")


def flatten_client(df):
    return df.select(
        *[
            F.col(camel(f["name"])).alias(f["name"])
            for f in CONTRACTS["cliente"]["fields"]
        ]
    )


def flatten_invoice(df):
    return df.select(
        *[
            F.col(camel(f["name"])).alias(f["name"])
            for f in CONTRACTS["factura"]["fields"]
        ]
    )


def flatten_child(df, table, array):
    child = df.select(
        *[F.col(camel(name)).alias(name) for name in INVOICE_KEY],
        F.explode(F.col(array)).alias("child"),
    )
    return child.select(
        *[
            (
                F.col(field["name"])
                if field["name"] in INVOICE_KEY
                else F.col(f"child.{camel(field['name'])}")
            ).alias(field["name"])
            for field in CONTRACTS[table]["fields"]
        ]
    )


def publish(spark, raw, source, output, table, stamp):
    target = output / f"fuente={table}" / "lote=02"
    target.parent.mkdir(parents=True, exist_ok=True)
    lock = target.parent / ".02.lock"
    lock.mkdir()
    stage = target.parent / f".staging-{uuid.uuid4().hex}"
    try:
        identity = {
            "version": VERSION,
            "table": table,
            "source_sha256": sha256(source),
            "schema_sha256": sha256(Path(__file__).with_name("historical_schema.json")),
            "ingested_at": stamp.isoformat(),
        }
        if target.exists():
            manifest = json.loads((target / "_manifest.json").read_text())
            if any(manifest.get(k) != v for k, v in identity.items()):
                raise ValueError(f"Existing batch differs: {table}")
            if manifest["parquet_sha256"] != parquet_checksums(target):
                raise ValueError(f"Parquet integrity failure: {table}")
            return {**manifest, "status": "already_processed"}
        raw = raw.repartition(2).cache()
        try:
            count = raw.count()
            typed = type_source(raw, table)
            fields = [f["name"] for f in CONTRACTS[table]["fields"]]
            payload = F.to_json(
                F.struct(*[F.col(name) for name in fields]),
                {"ignoreNullFields": "false"},
            )
            result = (
                typed.withColumn("_hash_registro", F.sha2(payload, 256))
                .withColumn("_origen", F.lit("archivo"))
                .withColumn("_fuente", F.lit(table))
                .withColumn("_lote", F.lit("02"))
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
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--ingested-at", required=True)
    args = parser.parse_args()
    stamp = datetime.fromisoformat(args.ingested_at)
    if stamp.utcoffset() is None:
        raise ValueError("Ingestion timestamp requires an offset")
    source = args.input.resolve()
    output = args.output.resolve()
    if "lote_03" in (part.lower() for part in source.parts):
        raise ValueError("Batch 03 is reserved")
    if source == output or source in output.parents or output in source.parents:
        raise ValueError("Input and output must be separate")
    clients, sales = source / "clientes.jsonl", source / "ventas.jsonl"
    check_jsonl(clients, {field.name for field in CLIENT_SCHEMA})
    check_jsonl(
        sales,
        {field.name for field in SALES_SCHEMA},
        {
            "detalle": {
                field.name for field in string_schema("detalle_factura", INVOICE_KEY)
            },
            "pagos": {
                field.name for field in string_schema("pago_factura", INVOICE_KEY)
            },
        },
    )
    spark = SparkSession.builder.appName("ceiba-bronze-02").getOrCreate()
    spark.sparkContext.setLogLevel("ERROR")
    spark.conf.set("spark.sql.session.timeZone", "UTC")
    spark.conf.set("spark.sql.ansi.enabled", "true")
    try:
        client_df = (
            spark.read.schema(CLIENT_SCHEMA)
            .option("mode", "FAILFAST")
            .json(str(clients))
        )
        sales_df = (
            spark.read.schema(SALES_SCHEMA).option("mode", "FAILFAST").json(str(sales))
        )
        items = [
            ("cliente", clients, flatten_client(client_df)),
            ("factura", sales, flatten_invoice(sales_df)),
            (
                "detalle_factura",
                sales,
                flatten_child(sales_df, "detalle_factura", "detalle"),
            ),
            ("pago_factura", sales, flatten_child(sales_df, "pago_factura", "pagos")),
        ]
        for table, origin, df in items:
            print(
                json.dumps(publish(spark, df, origin, output, table, stamp)), flush=True
            )
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
