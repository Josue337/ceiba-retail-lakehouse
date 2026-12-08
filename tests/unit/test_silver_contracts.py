import pytest

from pipelines.silver.contracts import (
    ALLOWED_BATCHES,
    BUSINESS_TIMEZONE,
    CONTRACTS,
    INCREMENTAL_TABLES,
    METADATA_COLUMNS,
    business_columns,
    business_key,
    expected_columns,
    required_columns,
    validate_batch,
    validate_table,
    version_column,
)


def test_operational_table_count():
    assert len(CONTRACTS) == 14


def test_business_timezone():
    assert BUSINESS_TIMEZONE == "America/Bogota"


def test_allowed_batches():
    assert ALLOWED_BATCHES == {
        "historical",
        "lote_01",
        "lote_02",
    }


@pytest.mark.parametrize(
    "batch",
    ["lote_03", "lote_04", "", "../lote_01"],
)
def test_reject_unauthorized_batch(batch):
    with pytest.raises(ValueError):
        validate_batch(batch)


@pytest.mark.parametrize(
    "batch",
    ["historical", "lote_01", "lote_02"],
)
def test_accept_authorized_batch(batch):
    validate_batch(batch)


def test_incremental_tables():
    assert INCREMENTAL_TABLES == {
        "cliente",
        "factura",
        "detalle_factura",
        "pago_factura",
    }


@pytest.mark.parametrize(
    ("table", "expected"),
    [
        (
            "cliente",
            ("tipo_documento", "numero_documento"),
        ),
        (
            "factura",
            ("cod_tienda", "prefijo", "numero"),
        ),
        (
            "detalle_factura",
            ("cod_tienda", "prefijo", "numero", "linea"),
        ),
        (
            "pago_factura",
            ("cod_tienda", "prefijo", "numero", "secuencia"),
        ),
    ],
)
def test_business_keys(table, expected):
    assert business_key(table) == expected


@pytest.mark.parametrize(
    "table",
    sorted(CONTRACTS),
)
def test_business_keys_are_required(table):
    assert set(business_key(table)) <= set(required_columns(table))


@pytest.mark.parametrize(
    "table",
    ["cliente", "factura", "tienda"],
)
def test_versioned_tables(table):
    assert version_column(table) == "updated_at"


@pytest.mark.parametrize(
    "table",
    ["detalle_factura", "pago_factura"],
)
def test_children_have_no_version_column(table):
    assert version_column(table) is None


def test_metadata_preserved():
    assert expected_columns("factura") == (
        business_columns("factura") + METADATA_COLUMNS
    )


def test_nullable_customer_reference():
    assert "cliente_num_doc" in business_columns("factura")
    assert "cliente_num_doc" not in required_columns("factura")


def test_monetary_precision():
    fields = {
        field["name"]: field["spark_type"] for field in CONTRACTS["factura"]["fields"]
    }
    for name in ("subtotal", "descuento", "iva", "total"):
        assert fields[name] == "decimal(14,2)"


def test_unknown_table_rejected():
    with pytest.raises(ValueError):
        validate_table("unknown")


def test_bronze_batch_priority():
    from pipelines.silver.contracts import BRONZE_BATCH_PRIORITY

    assert BRONZE_BATCH_PRIORITY == {
        "historical": 0,
        "01": 1,
        "02": 2,
        "03": 3,
    }


@pytest.mark.parametrize("batch", ["01", "02", "03", "catalogs"])
def test_internal_batch_is_not_official_identifier(batch):
    with pytest.raises(ValueError):
        validate_batch(batch)
