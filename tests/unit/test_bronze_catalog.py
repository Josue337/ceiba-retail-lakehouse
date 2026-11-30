"""Athena table definitions must match the official Bronze data types."""

import json

from scripts.catalog_bronze_athena import CONTRACT, SCHEMA, create_table_sql


def test_historical_ddl_preserves_decimal_and_technical_columns():
    contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    sql = create_table_sql(
        "ceiba_retail_lakehouse_dev_bronze",
        "test-bucket",
        "factura",
        contract["sources"]["factura"],
        schema,
    )
    assert "ceiba_retail_lakehouse_dev_bronze.factura" in sql
    assert "total decimal(14,2)" in sql
    assert "`_hash_registro` string" in sql
    assert "`_fecha_ingesta` date" in sql
    assert "bronze/fuente=factura/lote=historical/" in sql


def test_catalog_ddl_keeps_source_fields_as_strings():
    contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    sql = create_table_sql(
        "ceiba_retail_lakehouse_dev_bronze",
        "test-bucket",
        "divipola_geografia",
        contract["sources"]["divipola_geografia"],
        schema,
    )
    assert "codigo_municipio string" in sql
    assert "bronze/fuente=divipola_geografia/lote=catalogs/" in sql
