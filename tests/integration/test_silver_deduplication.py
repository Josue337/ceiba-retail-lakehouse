"""Integration tests for Silver business-key deduplication."""

from datetime import datetime
from decimal import Decimal

import pytest

pytest.importorskip("pyspark")

from pyspark.sql import SparkSession  # noqa: E402

from pipelines.bronze.historical import add_metadata  # noqa: E402
from pipelines.silver.deduplication import deduplicate  # noqa: E402


@pytest.fixture(scope="module")
def spark():
    session = (
        SparkSession.builder.master("local[2]")
        .appName("silver-deduplication-tests")
        .config("spark.ui.enabled", "false")
        .config("spark.sql.shuffle.partitions", "2")
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.sql.ansi.enabled", "true")
        .getOrCreate()
    )
    session.sparkContext.setLogLevel("ERROR")
    yield session
    session.stop()


INVOICE_SCHEMA = """
    cod_tienda string,
    prefijo string,
    numero bigint,
    cufe string,
    fecha_hora timestamp,
    num_caja smallint,
    cod_canal string,
    cliente_tipo_doc string,
    cliente_num_doc string,
    subtotal decimal(14,2),
    descuento decimal(14,2),
    iva decimal(14,2),
    total decimal(14,2),
    estado string,
    updated_at timestamp
"""


def invoice(
    spark,
    *,
    store="TEST01",
    number=100,
    total="50000.00",
    updated="2026-06-10T12:00:00",
    batch="historical",
    status="A",
):
    amount = Decimal(total)

    row = (
        store,
        "FV",
        number,
        None,
        datetime(2026, 6, 1, 12),
        1,
        "001",
        None,
        None,
        amount,
        Decimal("0.00"),
        Decimal("0.00"),
        amount,
        status,
        datetime.fromisoformat(updated),
    )

    df = spark.createDataFrame(
        [row],
        INVOICE_SCHEMA,
    )

    return add_metadata(
        df,
        "factura",
        "2026-12-01T20:00:00+00:00",
        origin="test",
        batch=batch,
    )


def reconcile(source, result):
    counts = {name: df.count() for name, df in result.items()}

    assert source.count() == sum(counts.values())

    return counts


def test_exact_duplicates(spark):
    row = invoice(spark)
    source = row.unionByName(row)

    result = deduplicate(source, "factura")

    assert reconcile(source, result) == {
        "clean": 1,
        "conflicts": 0,
        "duplicates": 1,
        "superseded": 0,
    }


def test_latest_update(spark):
    old = invoice(spark)

    new = invoice(
        spark,
        total="60000.00",
        updated="2026-07-15T12:00:00",
        batch="01",
    )

    source = old.unionByName(new)
    result = deduplicate(source, "factura")

    assert result["clean"].first().total == Decimal("60000.00")
    assert reconcile(source, result)["superseded"] == 1


def test_late_arrival(spark):
    recent = invoice(
        spark,
        total="60000.00",
        updated="2026-07-15T12:00:00",
        batch="01",
    )

    late = invoice(
        spark,
        total="55000.00",
        updated="2026-07-12T12:00:00",
        batch="02",
    )

    source = recent.unionByName(late)
    result = deduplicate(source, "factura")

    assert result["clean"].first()._lote == "01"
    assert reconcile(source, result)["superseded"] == 1


def test_equal_timestamp_conflict(spark):
    first = invoice(
        spark,
        total="50000.00",
        batch="02",
    )

    second = invoice(
        spark,
        total="70000.00",
        batch="02",
    )

    source = first.unionByName(second)
    result = deduplicate(source, "factura")

    assert reconcile(source, result) == {
        "clean": 0,
        "conflicts": 2,
        "duplicates": 0,
        "superseded": 0,
    }


def test_same_number_different_stores(spark):
    source = invoice(
        spark,
        store="TEST01",
    ).unionByName(invoice(spark, store="TEST02"))

    result = deduplicate(source, "factura")

    assert reconcile(source, result)["clean"] == 2


def test_latest_status_preserved(spark):
    old = invoice(spark, status="A")

    new = invoice(
        spark,
        status="C",
        updated="2026-07-15T12:00:00",
        batch="01",
    )

    source = old.unionByName(new)
    result = deduplicate(source, "factura")

    assert result["clean"].first().estado == "C"
    assert reconcile(source, result)["superseded"] == 1


def test_identical_content_across_batches(spark):
    source = invoice(spark).unionByName(invoice(spark, batch="02"))

    result = deduplicate(source, "factura")

    assert result["clean"].first()._lote == "02"
    assert reconcile(source, result)["duplicates"] == 1


def test_nonversioned_duplicates(spark):
    raw = spark.createDataFrame(
        [("001", "Test", False)],
        "cod_canal string, nombre string, es_digital boolean",
    )

    row = add_metadata(
        raw,
        "canal_venta",
        "2026-12-01T20:00:00+00:00",
    )

    source = row.unionByName(row)
    result = deduplicate(source, "canal_venta")

    assert reconcile(source, result)["clean"] == 1


def test_nonversioned_conflicts(spark):
    raw = spark.createDataFrame(
        [
            ("001", "Test A", False),
            ("001", "Test B", True),
        ],
        "cod_canal string, nombre string, es_digital boolean",
    )

    source = add_metadata(
        raw,
        "canal_venta",
        "2026-12-01T20:00:00+00:00",
    )

    result = deduplicate(source, "canal_venta")

    assert reconcile(source, result)["conflicts"] == 2


@pytest.mark.parametrize(
    "table",
    ["detalle_factura", "pago_factura"],
)
def test_children_require_parent_processing(spark, table):
    with pytest.raises(ValueError, match="parent-aware"):
        deduplicate(invoice(spark), table)


def test_missing_column_rejected(spark):
    source = invoice(spark).drop("updated_at")

    with pytest.raises(ValueError, match="Unexpected Silver columns"):
        deduplicate(source, "factura")


@pytest.mark.parametrize(
    ("column", "data_type"),
    [
        ("cod_tienda", "string"),
        ("prefijo", "string"),
        ("numero", "bigint"),
        ("updated_at", "timestamp"),
        ("total", "decimal(14,2)"),
        ("_lote", "string"),
        ("_fecha_ingesta", "timestamp"),
        ("_hash_registro", "string"),
        ("_origen", "string"),
        ("_fuente", "string"),
    ],
)
def test_required_null_rejected(spark, column, data_type):
    from pyspark.sql import functions as F

    source = invoice(spark).withColumn(
        column,
        F.lit(None).cast(data_type),
    )

    with pytest.raises(ValueError, match=f"null_{column}"):
        deduplicate(source, "factura")


@pytest.mark.parametrize(
    "batch",
    ["03", "lote_01", "lote_02", "unknown", ""],
)
def test_invalid_bronze_batch_rejected(spark, batch):
    source = invoice(spark, batch=batch)

    with pytest.raises(ValueError, match="invalid_batch"):
        deduplicate(source, "factura")


@pytest.mark.parametrize(
    ("column", "value", "error"),
    [
        ("cod_tienda", "   ", "empty_cod_tienda"),
        ("prefijo", "", "empty_prefijo"),
        ("_origen", "", "invalid_origin"),
        ("_fuente", "cliente", "invalid_source"),
        ("_hash_registro", "invalid", "invalid_hash"),
    ],
)
def test_invalid_metadata_and_strings(spark, column, value, error):
    from pyspark.sql import functions as F

    source = invoice(spark).withColumn(
        column,
        F.lit(value),
    )

    with pytest.raises(ValueError, match=error):
        deduplicate(source, "factura")


def test_wrong_monetary_type_rejected(spark):
    from pyspark.sql import functions as F

    source = invoice(spark).withColumn(
        "total",
        F.col("total").cast("double"),
    )

    with pytest.raises(
        ValueError,
        match=r"Unexpected Silver type: factura\.total",
    ):
        deduplicate(source, "factura")


def test_wrong_metadata_type_rejected(spark):
    from pyspark.sql import functions as F

    source = invoice(spark).withColumn(
        "_fecha_ingesta",
        F.col("_fecha_ingesta").cast("string"),
    )

    with pytest.raises(
        ValueError,
        match="Unexpected Silver metadata type",
    ):
        deduplicate(source, "factura")


def test_duplicate_column_rejected(spark):
    source = invoice(spark).select("*", "numero")

    with pytest.raises(
        ValueError,
        match="Unexpected Silver columns",
    ):
        deduplicate(source, "factura")


def test_incremental_nonversioned_table_rejected(spark):
    raw = spark.createDataFrame(
        [("001", "Test", False)],
        "cod_canal string, nombre string, es_digital boolean",
    )

    source = add_metadata(
        raw,
        "canal_venta",
        "2026-12-01T20:00:00+00:00",
        batch="01",
    )

    with pytest.raises(ValueError, match="invalid_batch"):
        deduplicate(source, "canal_venta")


def test_nullable_customer_fields_accepted(spark):
    source = invoice(spark)

    result = deduplicate(source, "factura")
    row = result["clean"].first()

    assert row.cliente_tipo_doc is None
    assert row.cliente_num_doc is None


def test_empty_dataframe(spark):
    source = invoice(spark).limit(0)

    result = deduplicate(source, "factura")

    assert reconcile(source, result) == {
        "clean": 0,
        "conflicts": 0,
        "duplicates": 0,
        "superseded": 0,
    }


def test_all_batch_priorities(spark):
    source = (
        invoice(spark, batch="historical")
        .unionByName(invoice(spark, batch="01"))
        .unionByName(invoice(spark, batch="02"))
    )

    result = deduplicate(source, "factura")

    assert result["clean"].first()._lote == "02"

    assert reconcile(source, result) == {
        "clean": 1,
        "conflicts": 0,
        "duplicates": 2,
        "superseded": 0,
    }


def test_historical_ingestion_normalized(spark):
    from pyspark.sql import functions as F

    from pipelines.silver.validation import normalize_ingestion

    source = invoice(spark).withColumn(
        "_fecha_ingesta",
        F.lit("2026-11-29").cast("date"),
    )

    normalized = normalize_ingestion(source, "factura")

    assert dict(normalized.dtypes)["_fecha_ingesta"] == "timestamp"

    row = normalized.select(
        F.date_format("_fecha_ingesta", "yyyy-MM-dd HH:mm:ss").alias("stamp")
    ).first()

    assert row.stamp == "2026-11-29 00:00:00"


def test_incremental_ingestion_preserved(spark):
    from pipelines.silver.validation import normalize_ingestion

    source = invoice(spark, batch="02")
    normalized = normalize_ingestion(source, "factura")

    assert source.schema == normalized.schema
    assert source.collect() == normalized.collect()


def test_normalization_requires_utc(spark):
    from pipelines.silver.validation import normalize_ingestion

    source = invoice(spark)

    previous = spark.conf.get("spark.sql.session.timeZone")

    try:
        spark.conf.set(
            "spark.sql.session.timeZone",
            "America/Bogota",
        )

        with pytest.raises(ValueError, match="timezone UTC"):
            normalize_ingestion(source, "factura")
    finally:
        spark.conf.set(
            "spark.sql.session.timeZone",
            previous,
        )


def test_mixed_ingestion_types_consolidated(spark):
    from pyspark.sql import functions as F

    from pipelines.silver.validation import normalize_ingestion

    historical = invoice(spark).withColumn(
        "_fecha_ingesta",
        F.lit("2026-11-29").cast("date"),
    )

    july = invoice(spark, batch="01")
    august = invoice(spark, batch="02")

    source = (
        normalize_ingestion(historical, "factura")
        .unionByName(normalize_ingestion(july, "factura"))
        .unionByName(normalize_ingestion(august, "factura"))
    )

    result = deduplicate(source, "factura")

    assert result["clean"].first()._lote == "02"
    assert reconcile(source, result)["duplicates"] == 2


DETAIL_SCHEMA = """
    cod_tienda string,
    prefijo string,
    numero bigint,
    linea smallint,
    sku string,
    cantidad decimal(10,3),
    precio_unitario decimal(12,2),
    descuento_linea decimal(12,2),
    iva_linea decimal(12,2),
    total_linea decimal(14,2)
"""


PAYMENT_SCHEMA = """
    cod_tienda string,
    prefijo string,
    numero bigint,
    secuencia smallint,
    cod_medio_pago string,
    valor decimal(14,2),
    franquicia string,
    cuotas smallint,
    num_autorizacion string
"""


def invoice_detail(
    spark,
    *,
    store="TEST01",
    number=100,
    line=1,
    total="50000.00",
    batch="historical",
):
    amount = Decimal(total)

    row = (
        store,
        "FV",
        number,
        line,
        "SKU001",
        Decimal("1.000"),
        amount,
        None,
        Decimal("0.00"),
        amount,
    )

    df = spark.createDataFrame(
        [row],
        DETAIL_SCHEMA,
    )

    return add_metadata(
        df,
        "detalle_factura",
        "2026-12-01T20:00:00+00:00",
        origin="test",
        batch=batch,
    )


def invoice_payment(
    spark,
    *,
    store="TEST01",
    number=100,
    sequence=1,
    amount="50000.00",
    batch="historical",
):
    row = (
        store,
        "FV",
        number,
        sequence,
        "001",
        Decimal(amount),
        None,
        None,
        None,
    )

    df = spark.createDataFrame(
        [row],
        PAYMENT_SCHEMA,
    )

    return add_metadata(
        df,
        "pago_factura",
        "2026-12-01T20:00:00+00:00",
        origin="test",
        batch=batch,
    )


def test_family_multiple_details_and_payments(spark):
    from pipelines.silver.invoice_family import (
        analyze_invoice_families,
    )

    invoices = invoice(
        spark,
        total="100000.00",
    )

    details = invoice_detail(
        spark,
        total="60000.00",
    ).unionByName(
        invoice_detail(
            spark,
            line=2,
            total="40000.00",
        )
    )

    payments = invoice_payment(
        spark,
        amount="30000.00",
    ).unionByName(
        invoice_payment(
            spark,
            sequence=2,
            amount="70000.00",
        )
    )

    result = analyze_invoice_families(invoices, details, payments)

    assert result["invoice_candidates"].count() == 1

    for name, df in result.items():
        if name != "invoice_candidates":
            assert df.count() == 0, name

    assert details.count() == 2
    assert payments.count() == 2

    assert details.groupBy().sum("total_linea").first()[0] == Decimal("100000.00")

    assert payments.groupBy().sum("valor").first()[0] == Decimal("100000.00")


@pytest.mark.parametrize(
    "table",
    ["detalle_factura", "pago_factura"],
)
def test_family_identical_children_not_conflicting(spark, table):
    from pipelines.silver.invoice_family import (
        conflicting_child_keys,
    )

    row = (
        invoice_detail(spark) if table == "detalle_factura" else invoice_payment(spark)
    )

    source = row.unionByName(row)

    assert conflicting_child_keys(source, table).count() == 0


def test_family_conflicting_details(spark):
    from pipelines.silver.invoice_family import (
        conflicting_child_keys,
    )

    source = invoice_detail(
        spark,
        total="50000.00",
    ).unionByName(
        invoice_detail(
            spark,
            total="60000.00",
        )
    )

    conflicts = conflicting_child_keys(source, "detalle_factura").collect()

    assert len(conflicts) == 1
    assert conflicts[0].numero == 100
    assert conflicts[0].linea == 1


def test_family_conflicting_payments(spark):
    from pipelines.silver.invoice_family import (
        conflicting_child_keys,
    )

    source = invoice_payment(
        spark,
        amount="50000.00",
    ).unionByName(
        invoice_payment(
            spark,
            amount="60000.00",
        )
    )

    conflicts = conflicting_child_keys(source, "pago_factura").collect()

    assert len(conflicts) == 1
    assert conflicts[0].secuencia == 1


def test_family_children_across_batches(spark):
    from pipelines.silver.invoice_family import (
        conflicting_child_keys,
    )

    source = invoice_detail(
        spark,
        total="50000.00",
        batch="01",
    ).unionByName(
        invoice_detail(
            spark,
            total="60000.00",
            batch="02",
        )
    )

    assert conflicting_child_keys(source, "detalle_factura").count() == 0


def test_family_orphan_detail(spark):
    from pipelines.silver.invoice_family import (
        orphan_children,
    )

    parents = invoice(spark)

    children = invoice_detail(
        spark,
        number=999,
    )

    result = orphan_children(children, parents)

    assert result.collect() == children.collect()
    assert result.schema == children.schema


def test_family_orphan_payment(spark):
    from pipelines.silver.invoice_family import (
        orphan_children,
    )

    parents = invoice(spark)

    children = invoice_payment(
        spark,
        number=999,
    )

    result = orphan_children(children, parents)

    assert result.collect() == children.collect()
    assert result.schema == children.schema


def test_family_orphan_in_same_batch(spark):
    from pipelines.silver.invoice_family import (
        orphan_children,
    )

    parents = invoice(
        spark,
        batch="01",
    )

    children = invoice_detail(
        spark,
        batch="02",
    )

    assert orphan_children(children, parents).count() == 1


def test_family_store_key_is_preserved(spark):
    from pipelines.silver.invoice_family import (
        orphan_children,
    )

    parents = invoice(
        spark,
        store="TEST01",
    )

    children = invoice_detail(
        spark,
        store="TEST02",
    )

    assert orphan_children(children, parents).count() == 1


def test_family_prefix_key_is_preserved(spark):
    from pyspark.sql import functions as F

    from pipelines.silver.invoice_family import (
        orphan_children,
    )

    parents = invoice(spark)

    children = invoice_detail(spark).withColumn(
        "prefijo",
        F.lit("NC"),
    )

    assert orphan_children(children, parents).count() == 1


def test_family_duplicate_parents_not_ambiguous(spark):
    from pipelines.silver.invoice_family import (
        ambiguous_parent_batches,
    )

    row = invoice(spark)
    source = row.unionByName(row)

    assert ambiguous_parent_batches(source).count() == 0


def test_family_multiple_versions_same_batch(spark):
    from pipelines.silver.invoice_family import (
        ambiguous_parent_batches,
    )

    source = invoice(
        spark,
        batch="02",
        updated="2026-08-10T12:00:00",
    ).unionByName(
        invoice(
            spark,
            batch="02",
            updated="2026-08-11T12:00:00",
        )
    )

    result = ambiguous_parent_batches(source).collect()

    assert len(result) == 1
    assert result[0]._lote == "02"


def test_family_versions_across_batches(spark):
    from pipelines.silver.invoice_family import (
        ambiguous_parent_batches,
    )

    source = invoice(
        spark,
        batch="01",
        updated="2026-07-10T12:00:00",
    ).unionByName(
        invoice(
            spark,
            batch="02",
            updated="2026-08-10T12:00:00",
        )
    )

    assert ambiguous_parent_batches(source).count() == 0


def test_family_equal_version_conflict(spark):
    from pipelines.silver.invoice_family import (
        analyze_invoice_families,
    )

    invoices = invoice(
        spark,
        batch="02",
        total="50000.00",
    ).unionByName(
        invoice(
            spark,
            batch="02",
            total="70000.00",
        )
    )

    result = analyze_invoice_families(
        invoices,
        invoice_detail(spark, batch="02"),
        invoice_payment(spark, batch="02"),
    )

    assert result["invoice_candidates"].count() == 0
    assert result["invoice_conflicts"].count() == 2
    assert result["ambiguous_parent_batches"].count() == 1


@pytest.mark.parametrize(
    ("table", "column", "data_type"),
    [
        ("detalle_factura", "cod_tienda", "string"),
        ("detalle_factura", "linea", "smallint"),
        ("pago_factura", "numero", "bigint"),
        ("pago_factura", "secuencia", "smallint"),
    ],
)
def test_family_invalid_child_key(spark, table, column, data_type):
    from pyspark.sql import functions as F

    from pipelines.silver.invoice_family import (
        analyze_invoice_families,
    )

    details = invoice_detail(spark)
    payments = invoice_payment(spark)

    invalid = F.lit(None).cast(data_type)

    if table == "detalle_factura":
        details = details.withColumn(column, invalid)
    else:
        payments = payments.withColumn(column, invalid)

    with pytest.raises(
        ValueError,
        match=f"null_{column}",
    ):
        analyze_invoice_families(
            invoice(spark),
            details,
            payments,
        )


def synthetic_family_issues(spark):
    return spark.createDataFrame(
        [
            ("TEST01", "FV", 100, "01", "DETAIL_CONFLICT"),
            ("TEST01", "FV", 100, "02", "PAYMENT_CONFLICT"),
            ("TEST01", "FV", 100, "02", "INVOICE_CONFLICT"),
        ],
        """
        cod_tienda string,
        prefijo string,
        numero bigint,
        _lote string,
        reason string
        """,
    )


def test_quality_summary_multiple_reasons(spark):
    from pipelines.silver.family_quality import (
        summarize_family_issues,
    )

    issues = synthetic_family_issues(spark)

    rows = summarize_family_issues(issues).collect()

    assert len(rows) == 1

    row = rows[0]

    assert row.reasons == [
        "DETAIL_CONFLICT",
        "INVOICE_CONFLICT",
        "PAYMENT_CONFLICT",
    ]

    assert row.affected_batches == ["01", "02"]
    assert row.issue_count == 3


@pytest.mark.parametrize(
    "table",
    ["factura", "detalle_factura", "pago_factura"],
)
def test_quality_split_preserves_records(spark, table):
    from pipelines.silver.family_quality import (
        split_by_family_issues,
    )

    builders = {
        "factura": invoice,
        "detalle_factura": invoice_detail,
        "pago_factura": invoice_payment,
    }

    builder = builders[table]

    affected = builder(spark, number=100)
    unaffected = builder(spark, number=200)

    source = affected.unionByName(unaffected)

    result = split_by_family_issues(
        source,
        synthetic_family_issues(spark),
    )

    review = result["requires_review"]
    clean = result["without_detected_issues"]

    assert review.collect() == affected.collect()
    assert clean.collect() == unaffected.collect()

    assert review.schema == source.schema
    assert clean.schema == source.schema

    assert review.count() + clean.count() == source.count()


def test_quality_split_preserves_duplicate_records(spark):
    from pipelines.silver.family_quality import (
        split_by_family_issues,
    )

    row = invoice_detail(spark)

    source = row.unionByName(row)

    result = split_by_family_issues(
        source,
        synthetic_family_issues(spark),
    )

    assert result["requires_review"].count() == 2

    assert result["without_detected_issues"].count() == 0


def test_quality_split_uses_complete_key(spark):
    from pipelines.silver.family_quality import (
        split_by_family_issues,
    )

    source = invoice(
        spark,
        store="TEST02",
        number=100,
    )

    result = split_by_family_issues(
        source,
        synthetic_family_issues(spark),
    )

    assert result["requires_review"].count() == 0

    assert result["without_detected_issues"].collect() == source.collect()


def test_quality_split_empty_issues(spark):
    from pipelines.silver.family_quality import (
        split_by_family_issues,
    )

    source = invoice(spark)

    issues = synthetic_family_issues(spark).limit(0)

    result = split_by_family_issues(source, issues)

    assert result["requires_review"].count() == 0

    assert result["without_detected_issues"].collect() == source.collect()


def test_quality_classifies_all_anomaly_sources(spark):
    from pipelines.silver.family_quality import (
        ANOMALY_SOURCES,
        family_issues,
    )

    source = invoice(spark, batch="02")

    diagnostics = {name: source.unionByName(source) for name in ANOMALY_SOURCES}

    rows = family_issues(diagnostics).collect()

    assert len(rows) == 6

    assert {row.reason for row in rows} == {
        "INVOICE_CONFLICT",
        "AMBIGUOUS_PARENT_BATCH",
        "DETAIL_CONFLICT",
        "PAYMENT_CONFLICT",
        "ORPHAN_DETAIL",
        "ORPHAN_PAYMENT",
    }

    assert {row._lote for row in rows} == {"02"}


@pytest.fixture(params=["detalle_factura", "pago_factura"])
def child_case(request):
    if request.param == "detalle_factura":
        return (
            request.param,
            invoice_detail,
            "total",
            "line",
        )

    return (
        request.param,
        invoice_payment,
        "amount",
        "sequence",
    )


def test_child_batch_exact_duplicates(spark, child_case):
    from pipelines.silver.child_deduplication import (
        deduplicate_children_by_batch,
    )

    table, builder, _, _ = child_case

    row = builder(spark, batch="01")

    source = row.unionByName(row)

    result = deduplicate_children_by_batch(source, table)

    assert result["candidates"].collect() == row.collect()
    assert result["duplicates"].collect() == row.collect()
    assert result["conflicts"].count() == 0

    assert all(frame.schema == source.schema for frame in result.values())


def test_child_batch_conflicting_payloads(spark, child_case):
    from pipelines.silver.child_deduplication import (
        deduplicate_children_by_batch,
    )

    table, builder, amount_arg, _ = child_case

    first = builder(
        spark,
        batch="01",
        **{amount_arg: "50000.00"},
    )

    second = builder(
        spark,
        batch="01",
        **{amount_arg: "60000.00"},
    )

    source = first.unionByName(second)

    result = deduplicate_children_by_batch(source, table)

    assert result["candidates"].count() == 0
    assert result["duplicates"].count() == 0
    assert result["conflicts"].count() == 2

    assert source.exceptAll(result["conflicts"]).count() == 0

    assert result["conflicts"].exceptAll(source).count() == 0


def test_child_batch_preserves_different_batches(spark, child_case):
    from pipelines.silver.child_deduplication import (
        deduplicate_children_by_batch,
    )

    table, builder, amount_arg, _ = child_case

    first = builder(
        spark,
        batch="01",
        **{amount_arg: "50000.00"},
    )

    second = builder(
        spark,
        batch="02",
        **{amount_arg: "60000.00"},
    )

    source = first.unionByName(second)

    result = deduplicate_children_by_batch(source, table)

    assert result["candidates"].count() == 2
    assert result["duplicates"].count() == 0
    assert result["conflicts"].count() == 0

    assert {row._lote for row in result["candidates"].collect()} == {"01", "02"}


def test_child_batch_preserves_multiple_children(spark, child_case):
    from pyspark.sql import functions as F

    from pipelines.silver.child_deduplication import (
        deduplicate_children_by_batch,
    )

    table, builder, amount_arg, key_arg = child_case

    first = builder(
        spark,
        batch="01",
        **{
            amount_arg: "60000.00",
            key_arg: 1,
        },
    )

    second = builder(
        spark,
        batch="01",
        **{
            amount_arg: "40000.00",
            key_arg: 2,
        },
    )

    source = first.unionByName(second).unionByName(first)

    result = deduplicate_children_by_batch(source, table)

    candidates = result["candidates"]

    assert candidates.count() == 2
    assert result["duplicates"].count() == 1
    assert result["conflicts"].count() == 0

    amount_column = "total_linea" if table == "detalle_factura" else "valor"

    total = candidates.agg(F.sum(amount_column)).first()[0]

    assert total == Decimal("100000.00")

    assert source.count() == sum(frame.count() for frame in result.values())


def test_child_batch_empty_input(spark, child_case):
    from pipelines.silver.child_deduplication import (
        deduplicate_children_by_batch,
    )

    table, builder, _, _ = child_case

    source = builder(spark).limit(0)

    result = deduplicate_children_by_batch(source, table)

    assert all(frame.count() == 0 for frame in result.values())


def test_child_batch_rejects_parent_table(spark):
    from pipelines.silver.child_deduplication import (
        deduplicate_children_by_batch,
    )

    with pytest.raises(
        ValueError,
        match="Only invoice child tables",
    ):
        deduplicate_children_by_batch(
            invoice(spark),
            "factura",
        )


def test_money_multiple_details_and_payments(spark):
    from pipelines.silver.reconciliation import (
        reconcile_invoice_batches,
    )

    invoices = invoice(spark, total="100000.00")

    details = invoice_detail(spark, line=1, total="60000.00").unionByName(
        invoice_detail(spark, line=2, total="40000.00")
    )

    payments = invoice_payment(spark, sequence=1, amount="30000.00").unionByName(
        invoice_payment(spark, sequence=2, amount="70000.00")
    )

    result = reconcile_invoice_batches(invoices, details, payments)

    rows = result.collect()

    assert len(rows) == 1

    row = rows[0]

    assert row.invoice_total == Decimal("100000.00")
    assert row.detail_count == 2
    assert row.payment_count == 2
    assert row.detail_total == Decimal("100000.00")
    assert row.payment_total == Decimal("100000.00")
    assert row.detail_difference == Decimal("0.00")
    assert row.payment_difference == Decimal("0.00")
    assert not row.missing_details
    assert not row.missing_payments


def test_money_detects_differences(spark):
    from pipelines.silver.reconciliation import (
        reconcile_invoice_batches,
    )

    result = reconcile_invoice_batches(
        invoice(spark, total="100000.00"),
        invoice_detail(spark, total="90000.00"),
        invoice_payment(spark, amount="80000.00"),
    )

    row = result.first()

    assert row.detail_difference == Decimal("10000.00")
    assert row.payment_difference == Decimal("20000.00")


def test_money_preserves_negative_differences(spark):
    from pipelines.silver.reconciliation import (
        reconcile_invoice_batches,
    )

    result = reconcile_invoice_batches(
        invoice(spark, total="100000.00"),
        invoice_detail(spark, total="110000.00"),
        invoice_payment(spark, amount="120000.00"),
    )

    row = result.first()

    assert row.detail_difference == Decimal("-10000.00")
    assert row.payment_difference == Decimal("-20000.00")


@pytest.mark.parametrize(
    "missing_table",
    ["detalle_factura", "pago_factura"],
)
def test_money_missing_children(spark, missing_table):
    from pipelines.silver.reconciliation import (
        reconcile_invoice_batches,
    )

    invoices = invoice(spark)
    details = invoice_detail(spark)
    payments = invoice_payment(spark)

    if missing_table == "detalle_factura":
        details = details.limit(0)
    else:
        payments = payments.limit(0)

    row = reconcile_invoice_batches(invoices, details, payments).first()

    if missing_table == "detalle_factura":
        assert row.missing_details
        assert row.detail_count == 0
        assert row.detail_total is None
        assert row.detail_difference is None
        assert not row.missing_payments
    else:
        assert row.missing_payments
        assert row.payment_count == 0
        assert row.payment_total is None
        assert row.payment_difference is None
        assert not row.missing_details


def test_money_preserves_decimal_precision(spark):
    from pipelines.silver.reconciliation import (
        reconcile_invoice_batches,
    )

    details = invoice_detail(spark, line=1, total="0.10").unionByName(
        invoice_detail(spark, line=2, total="0.20")
    )

    result = reconcile_invoice_batches(
        invoice(spark, total="0.30"),
        details,
        invoice_payment(spark, amount="0.30"),
    )

    row = result.first()

    assert isinstance(row.detail_total, Decimal)
    assert isinstance(row.payment_total, Decimal)
    assert row.detail_total == Decimal("0.30")
    assert row.payment_total == Decimal("0.30")
    assert row.detail_difference == Decimal("0.00")
    assert row.payment_difference == Decimal("0.00")


@pytest.mark.parametrize(
    "table",
    ["factura", "detalle_factura", "pago_factura"],
)
def test_money_rejects_duplicate_keys(spark, table):
    from pipelines.silver.reconciliation import (
        reconcile_invoice_batches,
    )

    frames = {
        "factura": invoice(spark),
        "detalle_factura": invoice_detail(spark),
        "pago_factura": invoice_payment(spark),
    }

    frames[table] = frames[table].unionByName(frames[table])

    with pytest.raises(
        ValueError,
        match=f"Non-unique reconciliation keys: {table}",
    ):
        reconcile_invoice_batches(
            frames["factura"],
            frames["detalle_factura"],
            frames["pago_factura"],
        )


def test_money_preserves_batch_boundaries(spark):
    from pipelines.silver.reconciliation import (
        reconcile_invoice_batches,
    )

    invoices = invoice(spark, batch="01", total="50000.00").unionByName(
        invoice(spark, batch="02", total="60000.00")
    )

    details = invoice_detail(spark, batch="01", total="50000.00").unionByName(
        invoice_detail(spark, batch="02", total="60000.00")
    )

    payments = invoice_payment(spark, batch="01", amount="50000.00").unionByName(
        invoice_payment(spark, batch="02", amount="60000.00")
    )

    rows = {
        row._lote: row
        for row in reconcile_invoice_batches(invoices, details, payments).collect()
    }

    assert set(rows) == {"01", "02"}

    assert rows["01"].detail_total == Decimal("50000.00")
    assert rows["02"].detail_total == Decimal("60000.00")

    for row in rows.values():
        assert row.detail_difference == Decimal("0.00")
        assert row.payment_difference == Decimal("0.00")


def test_money_preserves_store_boundaries(spark):
    from pipelines.silver.reconciliation import (
        reconcile_invoice_batches,
    )

    invoices = invoice(spark, store="TEST01", total="50000.00").unionByName(
        invoice(spark, store="TEST02", total="70000.00")
    )

    details = invoice_detail(spark, store="TEST01", total="50000.00").unionByName(
        invoice_detail(spark, store="TEST02", total="70000.00")
    )

    payments = invoice_payment(spark, store="TEST01", amount="50000.00").unionByName(
        invoice_payment(spark, store="TEST02", amount="70000.00")
    )

    rows = {
        row.cod_tienda: row
        for row in reconcile_invoice_batches(invoices, details, payments).collect()
    }

    assert set(rows) == {"TEST01", "TEST02"}

    assert rows["TEST01"].detail_total == Decimal("50000.00")
    assert rows["TEST02"].detail_total == Decimal("70000.00")

    for row in rows.values():
        assert row.detail_difference == Decimal("0.00")
        assert row.payment_difference == Decimal("0.00")


def test_money_preserves_invoice_status(spark):
    from pipelines.silver.reconciliation import (
        reconcile_invoice_batches,
    )

    result = reconcile_invoice_batches(
        invoice(spark, status="C"),
        invoice_detail(spark),
        invoice_payment(spark),
    )

    assert result.first().estado == "C"


def test_money_empty_input(spark):
    from pipelines.silver.reconciliation import (
        reconcile_invoice_batches,
    )

    result = reconcile_invoice_batches(
        invoice(spark).limit(0),
        invoice_detail(spark).limit(0),
        invoice_payment(spark).limit(0),
    )

    assert result.count() == 0
