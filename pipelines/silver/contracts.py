"""Silver contracts derived from the official Bronze schema."""

import json
from importlib.resources import files

from pipelines.ingestion.september_contract import SEPTEMBER, SEPTEMBER_TABLES

VERSION = "1.0.0"

BUSINESS_TIMEZONE = "America/Bogota"

ALLOWED_BATCHES = frozenset(
    {
        "historical",
        "lote_01",
        "lote_02",
    }
)

BRONZE_BATCH_PRIORITY = {
    "historical": 0,
    "01": 1,
    "02": 2,
    "03": 3,
}


INCREMENTAL_TABLES = frozenset(
    {
        "cliente",
        "factura",
        "detalle_factura",
        "pago_factura",
    }
)
INCREMENTAL_TABLES_BY_BATCH = {
    "01": INCREMENTAL_TABLES,
    "02": INCREMENTAL_TABLES,
    "03": SEPTEMBER_TABLES,
}

CONTRACTS = json.loads(
    files("pipelines.bronze")
    .joinpath("historical_schema.json")
    .read_text(encoding="utf-8")
)

VERSIONED_TABLES = {
    "cliente": "updated_at",
    "factura": "updated_at",
    "tienda": "updated_at",
}

INVOICE_KEY = (
    "cod_tienda",
    "prefijo",
    "numero",
)

CHILD_TABLES = frozenset(
    {
        "detalle_factura",
        "pago_factura",
    }
)

FAMILY_TABLES = CHILD_TABLES | {"factura"}
CATALOG_TABLES = frozenset({"divipola_geografia", "festivos_colombia", "metas_venta"})


METADATA_COLUMNS = (
    "_hash_registro",
    "_origen",
    "_fuente",
    "_lote",
    "_fecha_ingesta",
)


def validate_table(table):
    """Reject tables outside the operational contract."""
    if table not in CONTRACTS:
        raise ValueError(f"Unsupported Silver table: {table}")


def validate_batch(batch, *, allow_september=False):
    """Restrict processing to authorized batches."""
    if batch not in ALLOWED_BATCHES and not (allow_september and batch == SEPTEMBER):
        raise ValueError("Unsupported Silver batch")


def business_key(table):
    validate_table(table)
    return tuple(CONTRACTS[table]["business_key"])


def business_columns(table):
    validate_table(table)
    return tuple(field["name"] for field in CONTRACTS[table]["fields"])


def required_columns(table):
    validate_table(table)
    return tuple(
        field["name"] for field in CONTRACTS[table]["fields"] if not field["nullable"]
    )


def version_column(table):
    validate_table(table)
    return VERSIONED_TABLES.get(table)


def expected_columns(table):
    return business_columns(table) + METADATA_COLUMNS
