"""Distributed Bronze transformations for verified Landing bytes."""

import csv
import io

from pyspark.sql.types import StringType, StructField, StructType

from pipelines.bronze.historical import CONTRACTS
from pipelines.bronze.incremental_manifest import (
    EXPECTED_FILES,
    batch_number,
    expected_bronze_counts,
    load_contract,
    load_september_contract,
    validate_manifest,
    verify_checksum,
)
from pipelines.bronze.incremental_transform import (
    configure_spark,
    transform_table,
)
from pipelines.bronze.lote_01 import SOURCES
from pipelines.bronze.lote_02 import (
    CLIENT_SCHEMA,
    SALES_SCHEMA,
    flatten_child,
    flatten_client,
    flatten_invoice,
)
from pipelines.bronze.lote_03 import transform_september
from pipelines.ingestion.incremental_source import (
    csv_count,
    jsonl_counts,
)
from pipelines.ingestion.september_contract import SEPTEMBER

INPUT_PARTITIONS = 4


def distribute_rows(spark, rows):
    """Distribute verified records across Spark executors."""
    return spark.sparkContext.parallelize(
        rows,
        numSlices=INPUT_PARTITIONS,
    )


def read_csv_bytes(spark, content, table, filename, expected_count):
    """Validate and distribute CSV records using an explicit schema."""
    names = [field["name"] for field in CONTRACTS[table]["fields"]]

    text = content.decode("utf-8")

    count = csv_count(
        io.StringIO(text, newline=""),
        names,
        filename,
    )

    if count != expected_count:
        raise ValueError(f"CSV record count mismatch: {filename}")

    reader = csv.reader(
        io.StringIO(text, newline=""),
        strict=True,
    )

    next(reader)

    rows = [tuple(None if value == "" else value for value in row) for row in reader]

    schema = StructType([StructField(name, StringType(), True) for name in names])

    return spark.createDataFrame(
        distribute_rows(spark, rows),
        schema=schema,
    )


def read_jsonl_bytes(spark, content, schema):
    """Distribute original JSONL records without float conversion."""
    text = content.decode("utf-8")
    lines = list(io.StringIO(text))

    return (
        spark.read.schema(schema)
        .option("mode", "FAILFAST")
        .json(distribute_rows(spark, lines))
    )


def read_july_bytes(spark, sources, specs):
    """Read the four verified July CSV files."""
    return {
        table: read_csv_bytes(
            spark,
            sources[filename],
            table,
            filename,
            specs[filename]["records"],
        )
        for filename, table in SOURCES.items()
    }


def read_august_bytes(spark, sources, specs):
    """Validate JSONL sources and expand child arrays independently."""
    for filename, content in sources.items():
        jsonl_counts(
            io.StringIO(content.decode("utf-8")),
            CONTRACTS,
            specs[filename],
            filename,
        )

    clients = read_jsonl_bytes(
        spark,
        sources["clientes.jsonl"],
        CLIENT_SCHEMA,
    )

    sales = read_jsonl_bytes(
        spark,
        sources["ventas.jsonl"],
        SALES_SCHEMA,
    )

    return {
        "cliente": flatten_client(clients),
        "factura": flatten_invoice(sales),
        "detalle_factura": flatten_child(
            sales,
            "detalle_factura",
            "detalle",
        ),
        "pago_factura": flatten_child(
            sales,
            "pago_factura",
            "pagos",
        ),
    }


def validate_source_bytes(sources, manifest):
    """Reject missing, unexpected or modified source content."""
    number = batch_number(manifest["batch_id"], allow_september=True)

    if set(sources) != EXPECTED_FILES[number]:
        raise ValueError("Unexpected source inventory")

    for entry in manifest["files"]:
        content = sources[entry["name"]]

        if not isinstance(content, bytes):
            raise ValueError("Source content must be bytes")

        if len(content) != entry["size_bytes"]:
            raise ValueError(f"Source size mismatch: {entry['name']}")

        verify_checksum(content, entry["sha256"])


def transform_verified_batch(spark, manifest, sources, *, approval_sha256=None):
    """Transform verified Landing bytes into reconciled Bronze tables."""
    batch_id = manifest["batch_id"]
    number = batch_number(batch_id, allow_september=approval_sha256 is not None)

    contract, contract_sha256 = (
        load_september_contract() if batch_id == SEPTEMBER else load_contract()
    )

    validate_manifest(
        manifest,
        batch_id,
        contract,
        contract_sha256,
        approval_sha256=approval_sha256,
    )

    validate_source_bytes(sources, manifest)

    configure_spark(spark)

    if batch_id == SEPTEMBER:
        return transform_september(spark, sources, manifest, distribute_rows)

    specs = contract["batches"][batch_id]["files"]

    raw_tables = (
        read_july_bytes(spark, sources, specs)
        if number == "01"
        else read_august_bytes(spark, sources, specs)
    )

    expected = expected_bronze_counts(manifest, contract)

    if set(raw_tables) != set(expected):
        raise ValueError("Unexpected Bronze table inventory")

    results = {}

    for table, raw in raw_tables.items():
        if raw.count() != expected[table]:
            raise ValueError(f"Bronze input count mismatch: {table}")

        result = transform_table(
            raw,
            table,
            number,
            manifest["ingested_at"],
        )

        if result.count() != expected[table]:
            raise ValueError(f"Bronze output count mismatch: {table}")

        results[table] = result

    return results
