"""Opt-in synthetic Silver -> Gold -> PostgreSQL -> API integration."""

import json
import os
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from backend.handler import lambda_handler
from pipelines.common.control_store import ControlStore
from pipelines.common.publication_control import PublicationControl
from pipelines.common.publication_identity import build_identity
from pipelines.gold.execution import publish_local_gold
from pipelines.silver.execution import publish_local, read_local_publication
from tests.unit.test_phase2_publication import CONFIG, GOLD_OPTIONS
from tests.unit.test_publication_control import MemoryDynamoDB

DSN = os.environ.get("CEIBA_TEST_POSTGRES_DSN")
pytestmark = pytest.mark.skipif(
    not DSN, reason="Set CEIBA_TEST_POSTGRES_DSN for isolated PostgreSQL"
)
ROOT = Path(__file__).resolve().parents[2]
ROUTES = (
    "/sales/summary",
    "/sales/temporal",
    "/sales/geography",
    "/sales/customers",
    "/sales/products",
    "/sales/payments",
    "/sales/targets",
    "/sales/filters",
    "/lakehouse/status",
)


@pytest.fixture
def warehouse(request):
    if not DSN:
        pytest.skip("Set CEIBA_TEST_POSTGRES_DSN for isolated PostgreSQL")
    settings = conninfo_to_dict(DSN)
    host = settings.get("host", "")
    if (
        host not in {"127.0.0.1", "::1"}
        and not host.startswith("/")
        or settings.get("hostaddr")
        or settings.get("service")
        or os.environ.get("PGHOSTADDR")
        or os.environ.get("PGSERVICE")
        or "," in host
    ):
        pytest.fail("Use an explicit loopback address or local Unix socket")
    name = f"ceiba_phase2_test_{uuid4().hex}"
    with psycopg.connect(DSN, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    dsn = make_conninfo(DSN, dbname=name)
    with psycopg.connect(dsn, autocommit=True) as connection:
        migrations = sorted((ROOT / "sql/migrations").glob("*.sql"))
        for index, path in enumerate(
            migrations[: getattr(request, "param", len(migrations))]
        ):
            connection.execute(path.read_text())
            if index == 0:
                connection.execute(
                    (ROOT / "sql/bootstrap/optimized_storage.sql").read_text()
                )
        connection.execute("INSERT INTO dw.estados_venta_aprobados VALUES ('E')")
    # Retain the uniquely named test DB and avoid cleanup of existing evidence.
    return dsn


def configuration(silver_output, owner):
    ref = silver_output["current"]["output_manifest"]
    return replace(
        CONFIG,
        stage="gold",
        execution_id=owner,
        manifest_key=ref["manifest_key"],
        manifest_sha256=ref["manifest_sha256"],
        manifest_version_id=ref["manifest_version_id"],
    )


def silver_candidates(spark, seed, amount, lot, stamp):
    from pipelines.silver.contracts import CONTRACTS
    from pipelines.silver.reconciliation import reconcile_invoice_batches

    defaults = {
        "string": "TEST",
        "boolean": True,
        "smallint": 1,
        "bigint": 1,
        "date": date(2025, 1, 1),
        "timestamp": stamp,
    }
    prototype = {**seed["clean_non_family_tables"], **seed["final_family_tables"]}
    operational = {}
    for name, spec in CONTRACTS.items():
        source = prototype[name].collect() if name in prototype else []
        fields = spec["fields"]
        schema = ", ".join(f"{f['name']} {f['spark_type']}" for f in fields)
        schema += (
            ", _hash_registro string, _origen string, _fuente string,"
            " _lote string, _fecha_ingesta timestamp"
        )
        rows = []
        source = [row.asDict() for row in source]
        sequence = {"detalle_factura": "linea", "pago_factura": "secuencia"}.get(name)
        if sequence is not None:
            source.extend({**row, sequence: 2} for row in source[:])
        share = (amount / 2).quantize(Decimal("0.01"))
        for values in source:
            if name == "factura":
                values.update(subtotal=amount, total=amount, updated_at=stamp)
            elif name == "detalle_factura":
                values.update(
                    total_linea=share, precio_unitario=share, cantidad=Decimal("1.000")
                )
            elif name == "pago_factura":
                values.update(valor=share)
            record = []
            for field in fields:
                value = values.get(field["name"])
                if value is None and not field["nullable"]:
                    value = defaults[field["spark_type"]]
                record.append(value)
            batch = (
                lot
                if name in {"cliente", "factura", "detalle_factura", "pago_factura"}
                else "historical"
            )
            rows.append((*record, "a" * 64, "synthetic", name, batch, stamp))
        operational[name] = spark.createDataFrame(rows, schema)

    families = {name: operational.pop(name) for name in seed["final_family_tables"]}
    reconciled = reconcile_invoice_batches(*families.values()).localCheckpoint(
        eager=True
    )
    return {
        "clean_non_family_tables": operational,
        "non_family_audit": {
            name: {"conflicts": frame.limit(0)} for name, frame in operational.items()
        },
        "catalogs": seed["catalogs"],
        "family_issues": spark.createDataFrame(
            [],
            "cod_tienda string, prefijo string, numero long, "
            "_lote string, reason string",
        ),
        "family_review": {name: frame.limit(0) for name, frame in families.items()},
        "family_selection": {
            "candidate_tables": families,
            "pending_reconciliation": reconciled.limit(0),
            "accepted_reconciliation": reconciled,
        },
    }


def validate_api(monkeypatch, dsn, amount):
    def connect():
        return psycopg.connect(
            dsn, options="-c default_transaction_read_only=on -c role=ceiba_api"
        )

    monkeypatch.setattr("backend.sales.connect_database", connect)
    responses = {}
    for route in ROUTES:
        response = lambda_handler({"httpMethod": "GET", "path": route}, None)
        assert response["statusCode"] == 200, route
        responses[route] = json.loads(response["body"])
    assert Decimal(str(responses["/sales/summary"]["totalSales"])) == amount
    assert responses["/sales/summary"]["invoiceCount"] == 1


def warehouse_state(dsn):
    with psycopg.connect(dsn) as connection:
        return connection.execute("""
            SELECT f.factura_id,
                   (SELECT array_agg(v.venta_id ORDER BY v.linea)
                    FROM dw.fact_ventas v WHERE v.factura_id = f.factura_id),
                   (SELECT array_agg(p.pago_id ORDER BY p.secuencia)
                    FROM dw.fact_pagos p WHERE p.factura_id = f.factura_id),
                   f.total,
                   (SELECT sum(v.total_linea)
                    FROM dw.fact_ventas v WHERE v.factura_id = f.factura_id),
                   (SELECT sum(p.valor)
                    FROM dw.fact_pagos p WHERE p.factura_id = f.factura_id)
            FROM dw.fact_factura f
        """).fetchone()


@pytest.fixture
def spark_session():
    pytest.importorskip("pyspark")
    from pyspark.sql import SparkSession

    session = (
        SparkSession.builder.master("local[2]")
        .appName("ceiba-phase2-local")
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.sql.ansi.enabled", "true")
        .config("spark.sql.shuffle.partitions", "2")
        .config("spark.ui.enabled", "false")
        .getOrCreate()
    )
    yield session
    session.stop()


def test_silver_gold_postgres_api(monkeypatch, tmp_path, spark_session, warehouse):
    from tests.test_gold_pipeline import build_silver

    session = spark_session
    seed = build_silver(session)
    silver_store = ControlStore(MemoryDynamoDB(), "silver-local")
    gold_store = ControlStore(MemoryDynamoDB(), "gold-local", stage="gold")
    authorization = {
        "schema_version": "1.0.0",
        "stage": "silver-quarantine-authorization",
        "keys": [],
    }

    def publish_generation(
        number, amount, silver_predecessor=None, gold_predecessor=None
    ):
        owner = uuid4().hex
        config = replace(
            CONFIG, execution_id=owner, manifest_version_id=f"synthetic-v{number}"
        )
        silver_control = PublicationControl(
            silver_store,
            build_identity(
                config,
                expected_generation=number - 1,
                expected_predecessor=silver_predecessor,
            ),
            owner=owner,
            bootstrap_authorized=number == 1,
        )
        candidates = silver_candidates(
            session,
            seed,
            amount,
            f"0{number}",
            datetime(2026, 8, number, 12),
        )
        silver = publish_local(
            session, candidates, authorization, tmp_path / "silver", silver_control
        )
        manifest, _ = read_local_publication(session, silver["root"], silver_store)
        assert manifest["generation"] == number
        owner = uuid4().hex
        gold_control = PublicationControl(
            gold_store,
            build_identity(
                configuration(silver, owner),
                expected_generation=number - 1,
                expected_predecessor=gold_predecessor,
                gold_options=GOLD_OPTIONS,
            ),
            owner=owner,
            bootstrap_authorized=number == 1,
        )
        with psycopg.connect(warehouse) as connection:
            args = (
                session,
                connection,
                silver["root"],
                silver_store,
                gold_control,
                b"s" * 32,
                tmp_path / "gold",
            )
            gold = publish_local_gold(*args)
            assert publish_local_gold(*args)["status"] == "ALREADY_PUBLISHED"
        validate_api(monkeypatch, warehouse, amount)
        return silver, gold, args

    silver, gold, first_args = publish_generation(1, Decimal("50000.00"))
    before = warehouse_state(warehouse)
    _, after, _ = publish_generation(
        2,
        Decimal("50000.02"),
        silver["current"]["fingerprint"],
        gold["fingerprint"],
    )
    current = warehouse_state(warehouse)
    assert current[:3] == before[:3]
    assert current[3:] == (Decimal("50000.02"),) * 3
    assert after["changes"]["fact_factura"] == {"inserted": 0, "updated": 1}

    with psycopg.connect(warehouse) as connection:
        args = (first_args[0], connection, *first_args[2:])
        assert publish_local_gold(*args)["status"] == "REJECTED_STALE"
