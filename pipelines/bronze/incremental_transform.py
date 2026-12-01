"""Reusable Bronze transformations for verified incremental source files."""

from datetime import datetime
from pathlib import Path

from pipelines.bronze.historical import (
    add_metadata,
    type_source,
)
from pipelines.bronze.incremental_manifest import (
    EXPECTED_FILES,
    validate_batch_id,
)
from pipelines.bronze.lote_01 import SOURCES, read_csv
from pipelines.bronze.lote_02 import (
    CLIENT_SCHEMA,
    INVOICE_KEY,
    SALES_SCHEMA,
    check_jsonl,
    flatten_child,
    flatten_client,
    flatten_invoice,
    string_schema,
)


def configure_spark(spark):
    """Use consistent timestamp and conversion settings."""
    spark.conf.set("spark.sql.session.timeZone", "UTC")
    spark.conf.set("spark.sql.ansi.enabled", "true")


def transform_table(raw, table, batch_id, ingested_at):
    """Convert business fields and preserve Bronze metadata."""
    validate_batch_id(batch_id)

    stamp = datetime.fromisoformat(ingested_at)

    if stamp.utcoffset() is None:
        raise ValueError("Ingestion timestamp requires an offset")

    typed = type_source(raw, table)

    return add_metadata(
        typed,
        table,
        stamp.isoformat(),
        origin="archivo",
        batch=batch_id,
        ingestion_type="timestamp",
    )


def read_july(spark, directory):
    """Read the four CSV sources for batch 01."""
    return {
        table: read_csv(spark, directory / filename, table)
        for filename, table in SOURCES.items()
    }


def read_august(spark, directory):
    """Read JSONL sources and expand child arrays independently."""
    clients = directory / "clientes.jsonl"
    sales = directory / "ventas.jsonl"

    check_jsonl(
        clients,
        {field.name for field in CLIENT_SCHEMA},
    )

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

    client_df = (
        spark.read.schema(CLIENT_SCHEMA).option("mode", "FAILFAST").json(str(clients))
    )

    sales_df = (
        spark.read.schema(SALES_SCHEMA).option("mode", "FAILFAST").json(str(sales))
    )

    return {
        "cliente": flatten_client(client_df),
        "factura": flatten_invoice(sales_df),
        "detalle_factura": flatten_child(sales_df, "detalle_factura", "detalle"),
        "pago_factura": flatten_child(sales_df, "pago_factura", "pagos"),
    }


def transform_batch(spark, directory, batch_id, ingested_at):
    """Transform a verified local batch without publishing it."""
    validate_batch_id(batch_id)

    stamp = datetime.fromisoformat(ingested_at)

    if stamp.utcoffset() is None:
        raise ValueError("Ingestion timestamp requires an offset")

    directory = Path(directory).resolve()

    if "lote_03" in (part.lower() for part in directory.parts):
        raise ValueError("Batch 03 is reserved")

    if not directory.is_dir():
        raise ValueError("Input directory does not exist")

    for filename in sorted(EXPECTED_FILES[batch_id]):
        if not (directory / filename).is_file():
            raise ValueError(f"Missing source file: {filename}")

    configure_spark(spark)

    raw_tables = (
        read_july(spark, directory)
        if batch_id == "01"
        else read_august(spark, directory)
    )

    return {
        table: transform_table(raw, table, batch_id, stamp.isoformat())
        for table, raw in raw_tables.items()
    }
