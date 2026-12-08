"""Exercise migration 016 through Gold using only synthetic warehouse snapshots."""

import os
from contextlib import contextmanager
from datetime import date, datetime
from decimal import Decimal
from statistics import median
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import Mock

import psycopg
import pytest
from psycopg import sql

from pipelines.common.control_store import ControlStore
from pipelines.common.publication_control import LEASE_SECONDS
from pipelines.gold.execution import local_receipt, publish_gold
from pipelines.gold.loader import TABLE_COLUMNS
from pipelines.gold.publication import WAREHOUSE_LOCK_ID
from tests.integration.test_gold_rollback import Rows, audit_state, snapshot
from tests.integration.test_phase2_local import ROOT, warehouse  # noqa: F401
from tests.unit.test_phase2_publication import gold_control
from tests.unit.test_publication_control import MemoryDynamoDB

VERSION = "016"
MIGRATION = ROOT / "sql/migrations/016_product_monthly_aggregates.sql"
BENCHMARK = ROOT / "scripts/benchmarks/query_optimization"
REFRESH = "SELECT dw_product_monthly.refresh_generation(%s::bigint, %s::text)"
ETL = "-c role=ceiba_etl"
API = "-c role=ceiba_api"
AUGUST = date(2026, 8, 1)
SEPTEMBER = date(2026, 9, 1)
OCTOBER = date(2026, 10, 1)
AMOUNT = Decimal("12.31")


def data_for_months(months, *, invoices=1, correction=0, cancel=False):
    data = snapshot(AMOUNT, datetime(2026, 8, 1, 10))
    dim, facts = data["dimensions"], data["facts"]
    calendar = dim["dim_fecha"].rows[0]
    dim["dim_fecha"] = Rows(
        "dim_fecha",
        *(
            (int(day.strftime("%Y%m%d")), day, day.year, day.month, *calendar[4:])
            for day in months
        ),
    )
    prototype = {
        table: facts[table].rows[0]
        for table in ("fact_factura", "fact_ventas", "fact_pagos")
    }
    rows = {table: [] for table in prototype}
    for index, day in enumerate(months):
        for offset in range(invoices + int(cancel and index == 1)):
            key = ("TEST01", "FV", (index + 1) * 100_000 + offset)
            revised = index == 0 and offset < (max(1, invoices // 10))
            amount = AMOUNT + Decimal("0.01") * correction * revised
            status = "A" if cancel and index == 1 and offset == 0 else "E"
            invoice = prototype["fact_factura"]
            rows["fact_factura"].append(
                (
                    *key,
                    int(day.strftime("%Y%m%d")),
                    *invoice[4:7],
                    amount,
                    *invoice[8:10],
                    amount,
                    status,
                    datetime(2026, 11, 1 + correction, 10),
                    invoice[-1],
                )
            )
            line = prototype["fact_ventas"]
            rows["fact_ventas"].append(
                (
                    *key,
                    *line[3:6],
                    amount,
                    *line[7:9],
                    amount,
                )
            )
            rows["fact_pagos"].append(
                (*key, *prototype["fact_pagos"][3:5], amount, None, None)
            )
    for table, values in rows.items():
        facts[table] = Rows(table, *values)
    return data


def publish(connection, control, generation, data, destination, *, enabled=False):
    return publish_gold(
        connection,
        control,
        lambda: ({"generation": generation, "fingerprint": "d" * 64}, None),
        lambda _: data,
        lambda: None,
        lambda ref, body: local_receipt(destination, ref, body),
        monthly_aggregates_version=VERSION if enabled else None,
    )


def install(dsn):
    with psycopg.connect(dsn, autocommit=True) as admin:
        admin.execute(MIGRATION.read_text())


def initialize(dsn, control):
    with psycopg.connect(dsn, options=ETL) as connection:
        return connection.execute(REFRESH, (1, control.fingerprint)).fetchone()[0]


def stock_state(dsn):
    with psycopg.connect(dsn) as admin:
        return {
            table: admin.execute(
                sql.SQL("SELECT * FROM dw.{} ORDER BY 1, 2, 3").format(
                    sql.Identifier(table)
                )
            ).fetchall()
            for table in TABLE_COLUMNS
        }


def aggregate_state(dsn):
    with psycopg.connect(dsn) as admin:
        return (
            admin.execute("SELECT * FROM dw_product_monthly.current").fetchone(),
            admin.execute("SELECT * FROM dw_product_monthly.dirty").fetchone(),
            admin.execute(
                "SELECT *, xmin::text FROM dw_product_monthly.monthly ORDER BY 1, 2, 3"
            ).fetchall(),
        )


def invoice_references(dsn):
    with psycopg.connect(dsn) as admin:
        return dict(
            (row[:3], row[3:])
            for row in admin.execute("""
                SELECT t.cod_tienda, f.prefijo, f.numero, f.factura_id, v.venta_id,
                       p.pago_id, f.fecha_id, f.hora_id, t.tienda_id, f.cliente_id,
                       f.canal_id, v.producto_id, p.medio_pago_id
                FROM dw.fact_factura f
                JOIN dw.dim_tienda t USING (tienda_id)
                JOIN dw.fact_ventas v USING (factura_id)
                JOIN dw.fact_pagos p USING (factura_id)
                ORDER BY 1, 2, 3
            """)
        )


def audit(dsn):
    with psycopg.connect(dsn, autocommit=True) as admin:
        admin.execute(
            (BENCHMARK / "audit_monthly_016.sql").read_text().split("\n", 1)[1]
        )


@pytest.mark.parametrize("warehouse", [15], indirect=True)
def test_monthly_transaction_and_recovery(warehouse, tmp_path):  # noqa: F811
    store = ControlStore(MemoryDynamoDB(), "control", stage="gold")
    clock = [1000]
    first = gold_control(store, clock, "a" * 32)
    months = (AUGUST, SEPTEMBER, OCTOBER)
    baseline = data_for_months(months)
    with psycopg.connect(warehouse, options=ETL) as writer:
        assert publish(writer, first, 1, baseline, tmp_path)["status"] == "PUBLISHED"
    first_db = stock_state(warehouse)
    first_ids = invoice_references(warehouse)
    first_receipt = audit_state(warehouse)
    first_control = store.read("CURRENT")

    def next_attempt(owner):
        return gold_control(
            store, clock, owner * 32, generation=1, predecessor=first.fingerprint
        )

    revised = data_for_months(months, correction=1, cancel=True)
    # Keep the same invoice timestamp on the untouched October rows.
    invoices = revised["facts"]["fact_factura"].rows
    revised["facts"]["fact_factura"] = Rows(
        "fact_factura", *invoices[:-1], baseline["facts"]["fact_factura"].rows[-1]
    )
    customer = revised["dimensions"]["dim_cliente"].rows[0]
    revised["dimensions"]["dim_cliente"] = Rows("dim_cliente", (*customer[:-1], "M"))

    with psycopg.connect(warehouse, options=ETL) as writer:
        with pytest.raises(ValueError, match="Unsupported Gold monthly"):
            publish_gold(
                writer, first, None, None, None, None, monthly_aggregates_version="017"
            )
        with pytest.raises(psycopg.errors.InvalidSchemaName):
            publish(writer, next_attempt("b"), 2, revised, tmp_path, enabled=True)
    assert audit_state(warehouse) == first_receipt
    assert stock_state(warehouse) == first_db

    install(warehouse)
    assert initialize(warehouse, first) == {
        "status": "rebuilt",
        "generation": 1,
        "rows": 12,
        "months_rebuilt": 3,
    }
    assert initialize(warehouse, first)["status"] == "already_current"
    before = aggregate_state(warehouse)
    audit(warehouse)

    # Fail inside 016 after the monthly rows and current have been written.
    with psycopg.connect(warehouse) as admin:
        admin.execute("""
            CREATE FUNCTION public.fail_refresh() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
                IF NOT NEW.full_rebuild AND cardinality(NEW.months) = 0 THEN
                    RAISE EXCEPTION 'induced refresh failure';
                END IF;
                RETURN NEW;
            END $$;
            CREATE TRIGGER fail_refresh BEFORE UPDATE ON dw_product_monthly.dirty
            FOR EACH ROW EXECUTE FUNCTION public.fail_refresh()
        """)
    clock[0] += LEASE_SECONDS + 1
    with psycopg.connect(warehouse, options=ETL) as writer:
        with pytest.raises(psycopg.errors.RaiseException, match="induced refresh"):
            publish(writer, next_attempt("c"), 2, revised, tmp_path, enabled=True)
    assert stock_state(warehouse) == first_db
    assert audit_state(warehouse) == first_receipt
    assert aggregate_state(warehouse) == before
    assert store.read("CURRENT") == first_control
    assert len(list(tmp_path.glob("*/_published.json"))) == 1

    with psycopg.connect(warehouse) as admin:
        admin.execute("DROP TRIGGER fail_refresh ON dw_product_monthly.dirty")
        admin.execute("DROP FUNCTION public.fail_refresh()")

    clock[0] += LEASE_SECONDS + 1
    fenced = next_attempt("9")
    renew = fenced.renew

    def renew_then_lose(token):
        renew(token)
        clock[0] += LEASE_SECONDS + 1

    with psycopg.connect(warehouse, options=ETL) as writer:
        fenced.renew = renew_then_lose
        with pytest.raises(ValueError, match="Publication ownership lost"):
            publish(writer, fenced, 2, revised, tmp_path, enabled=True)
    assert stock_state(warehouse) == first_db
    assert audit_state(warehouse) == first_receipt
    assert aggregate_state(warehouse) == before
    assert store.read("CURRENT") == first_control

    committing = next_attempt("d")
    with psycopg.connect(warehouse, options=ETL) as writer:

        @contextmanager
        def unknown_commit():
            with writer.transaction():
                yield
                assert store.read("CURRENT") == first_control
                assert audit_state(warehouse) == first_receipt
                assert aggregate_state(warehouse) == before
            raise TimeoutError("lost COMMIT acknowledgment")

        lost = SimpleNamespace(
            info=writer.info, cursor=writer.cursor, transaction=unknown_commit
        )
        with pytest.raises(TimeoutError, match="lost COMMIT"):
            publish(lost, committing, 2, revised, tmp_path, enabled=True)

    assert store.read("CURRENT") == first_control
    pointer, count = audit_state(warehouse)
    assert count == 2 and pointer[:4:3] == (2, committing.fingerprint)
    committed = stock_state(warehouse)
    after = aggregate_state(warehouse)
    assert after[0][1:3] == (2, committing.fingerprint)
    assert after[1] == (True, False, [])
    assert [row for row in after[2] if row[0] == OCTOBER] == [
        row for row in before[2] if row[0] == OCTOBER
    ]
    assert [(r[0], r[5]) for r in after[2] if r[1] == 3] == [
        (AUGUST, AMOUNT + Decimal("0.01")),
        (SEPTEMBER, AMOUNT),
        (OCTOBER, AMOUNT),
    ]
    ids = invoice_references(warehouse)
    assert {key: ids[key] for key in first_ids} == first_ids
    new_keys = ids.keys() - first_ids.keys()
    assert new_keys == {("TEST01", "FV", 200001)}
    assert all(row[0] < ids[next(iter(new_keys))][0] for row in first_ids.values())
    assert all(
        committed[table] == first_db[table]
        for table in first_db.keys()
        - {"dim_cliente", "fact_factura", "fact_ventas", "fact_pagos"}
    )
    audit(warehouse)

    clock[0] += LEASE_SECONDS + 1
    recovered = next_attempt("e")
    never_read = Mock(side_effect=AssertionError("must reuse committed receipt"))
    with psycopg.connect(warehouse, options=ETL) as writer:

        def recover():
            return publish_gold(
                writer,
                recovered,
                never_read,
                never_read,
                never_read,
                lambda ref, body: local_receipt(tmp_path, ref, body),
                monthly_aggregates_version=VERSION,
            )

        result = recover()
        assert result["status"] == "RECOVERED" and result["execution_id"] == "d" * 32
        assert recover()["status"] == "ALREADY_PUBLISHED"
        with pytest.raises(psycopg.errors.NoDataFound):
            writer.execute(REFRESH, (1, first.fingerprint))
    assert audit_state(warehouse) == (pointer, count)
    assert stock_state(warehouse) == committed
    assert aggregate_state(warehouse) == after
    assert store.read("CURRENT")["CURRENT"]["generation"] == 2
    assert len(list(tmp_path.glob("*/_published.json"))) == 2

    changed = data_for_months(months, correction=1, cancel=True)
    changed["dimensions"]["dim_cliente"] = revised["dimensions"]["dim_cliente"]
    product = changed["dimensions"]["dim_producto"].rows[0]
    changed_product = (*product[:2], "CC2", "Categoria corregida", *product[4:])
    changed["dimensions"]["dim_producto"] = Rows(
        "dim_producto", changed_product, ("SKU2", *changed_product[1:])
    )
    for group, table in (
        ("dimensions", "dim_tienda"),
        ("dimensions", "dim_horario_tienda"),
        ("facts", "fact_metas"),
        ("facts", "fact_factura"),
        ("facts", "fact_ventas"),
        ("facts", "fact_pagos"),
    ):
        rows = revised[group][table].rows
        new_row = ("TEST02", *rows[0][1:])
        if table == "fact_ventas":
            new_row = (*new_row[:4], "SKU2", *new_row[5:])
        changed[group][table] = Rows(table, *rows, new_row)
    next_control = gold_control(
        store, clock, "f" * 32, generation=2, predecessor=committing.fingerprint
    )
    with psycopg.connect(warehouse, options=ETL) as writer:
        assert (
            publish(writer, next_control, 3, changed, tmp_path, enabled=True)["status"]
            == "PUBLISHED"
        )
    expanded_ids = invoice_references(warehouse)
    assert {key: expanded_ids[key] for key in ids} == ids
    assert expanded_ids.keys() - ids.keys() == {("TEST02", "FV", 100000)}
    # Invoice, line, payment, store and product surrogate IDs are newly allocated.
    for index in (0, 1, 2, 5, 8):
        assert expanded_ids[("TEST02", "FV", 100000)][index] not in {
            row[index] for row in ids.values()
        }
    with psycopg.connect(warehouse) as admin:
        assert admin.execute("""
            SELECT t.cod_tienda, m.meta_venta
            FROM dw.fact_metas m JOIN dw.dim_tienda t USING (tienda_id)
            ORDER BY 1
        """).fetchall() == [("TEST01", Decimal("75000")), ("TEST02", Decimal("75000"))]
    assert all(
        row[2] == '["CC2", "Categoria corregida"]'
        for row in aggregate_state(warehouse)[2]
        if row[1] == 5
    )
    audit(warehouse)
    rebuilt = aggregate_state(warehouse)
    no_changes = gold_control(
        store, clock, "1" * 32, generation=3, predecessor=next_control.fingerprint
    )
    with psycopg.connect(warehouse, options=ETL) as writer:
        result = publish(writer, no_changes, 4, changed, tmp_path, enabled=True)
    assert all(
        changes == {"inserted": 0, "updated": 0}
        for changes in result["changes"].values()
    )
    current, dirty, rows = aggregate_state(warehouse)
    assert current[1:3] == (4, no_changes.fingerprint)
    assert (dirty, rows) == rebuilt[1:]


@pytest.mark.parametrize("warehouse", [15], indirect=True)
def test_monthly_permissions_and_inconsistent_state(warehouse, tmp_path):  # noqa: F811
    store = ControlStore(MemoryDynamoDB(), "control", stage="gold")
    clock = [1000]
    data = data_for_months((AUGUST,))
    first = gold_control(store, clock, "a" * 32)
    with psycopg.connect(warehouse, options=ETL) as writer:
        publish(writer, first, 1, data, tmp_path)
    install(warehouse)

    with psycopg.connect(warehouse, options=ETL) as writer:
        # An already-published run cannot silently initialize missing state.
        with pytest.raises(ValueError, match="Unexpected monthly"):
            publish(writer, first, 1, data, tmp_path, enabled=True)
    assert aggregate_state(warehouse)[0] is None
    initialize(warehouse, first)
    before = aggregate_state(warehouse)

    with psycopg.connect(warehouse) as admin:
        assert admin.execute("""
            SELECT count(*) FROM pg_trigger
            WHERE tgfoid = 'dw_product_monthly.record_change()'::regprocedure
                AND NOT tgisinternal AND tgenabled = 'O'
        """).fetchone() == (24,)
        assert admin.execute("""
            SELECT prosecdef, proconfig,
                   has_function_privilege('ceiba_etl', oid, 'EXECUTE'),
                   has_function_privilege('ceiba_api', oid, 'EXECUTE'),
                   has_schema_privilege('ceiba_api', pronamespace, 'USAGE')
            FROM pg_proc
            WHERE oid = to_regprocedure(
                'dw_product_monthly.refresh_generation(bigint,text)'
            )
        """).fetchone() == (
            True,
            ["search_path=pg_catalog, pg_temp"],
            True,
            False,
            False,
        )
        admin.execute("SELECT pg_advisory_xact_lock(%s)", (WAREHOUSE_LOCK_ID,))
        with psycopg.connect(warehouse, options=ETL) as writer:
            with pytest.raises(RuntimeError, match="publication is running"):
                publish(writer, first, 1, data, tmp_path, enabled=True)
        admin.execute("DELETE FROM dw.fact_ventas")
        assert admin.execute(
            "SELECT months FROM dw_product_monthly.dirty"
        ).fetchone() == ([AUGUST],)
        assert not admin.execute(
            "SELECT dw_product_monthly.can_serve(NULL, NULL, NULL, NULL)"
        ).fetchone()[0]
        admin.rollback()
    assert aggregate_state(warehouse) == before

    with psycopg.connect(warehouse, options=API) as reader:
        with pytest.raises(psycopg.errors.InsufficientPrivilege), reader.transaction():
            reader.execute(REFRESH, (1, first.fingerprint))
        with pytest.raises(psycopg.errors.InsufficientPrivilege), reader.transaction():
            reader.execute("SELECT * FROM dw.fact_ventas")
        with pytest.raises(psycopg.errors.InsufficientPrivilege), reader.transaction():
            reader.execute("SELECT * FROM dw_product_monthly.monthly")
        exact = reader.execute(
            "SELECT dw.product_analytics(%s, %s, %s, %s)",
            (AUGUST, date(2026, 8, 31), None, None),
        ).fetchone()[0]
    with psycopg.connect(warehouse, options=ETL) as writer:
        with pytest.raises(psycopg.errors.InsufficientPrivilege), writer.transaction():
            writer.execute("DELETE FROM dw.fact_ventas")
        with pytest.raises(psycopg.errors.InsufficientPrivilege), writer.transaction():
            writer.execute("SELECT * FROM dw_product_monthly.monthly")

    with psycopg.connect(warehouse) as admin:
        for params in (
            (AUGUST, date(2026, 8, 31), None, None),
            (AUGUST, date(2026, 8, 2), None, None),
            (AUGUST, date(2026, 8, 31), "11001", "TEST01"),
        ):
            assert admin.execute(
                """
                SELECT dw.product_analytics(%s, %s, %s, %s)
                    = dw_product_monthly.product_analytics_015(%s, %s, %s, %s)
            """,
                params * 2,
            ).fetchone() == (True,)
        admin.execute("UPDATE dw_product_monthly.current SET generation = 2")
    with psycopg.connect(warehouse, options=ETL) as writer:
        with pytest.raises(
            psycopg.errors.RaiseException, match="Obsolete or conflicting"
        ):
            publish(writer, first, 1, data, tmp_path, enabled=True)

    with psycopg.connect(warehouse, autocommit=True) as admin:
        admin.execute((ROOT / "sql/rollback" / MIGRATION.name).read_text())
    with psycopg.connect(warehouse, options=API) as reader:
        assert (
            reader.execute(
                "SELECT dw.product_analytics(%s, %s, %s, %s)",
                (AUGUST, date(2026, 8, 31), None, None),
            ).fetchone()[0]
            == exact
        )


@pytest.mark.skipif(
    os.environ.get("CEIBA_TEST_MONTHLY_BENCHMARK") != "1",
    reason="Opt in to the isolated differential timing comparison",
)
@pytest.mark.parametrize("warehouse", [15], indirect=True)
@pytest.mark.parametrize("mode", ["015-disabled", "016-disabled", "016-enabled"])
def test_monthly_differential_cost(warehouse, tmp_path, mode):  # noqa: F811
    store = ControlStore(MemoryDynamoDB(), "control", stage="gold")
    clock = [1000]
    predecessor = gold_control(store, clock, "a" * 32)
    months = tuple(date(2026, month, 1) for month in range(1, 13))
    with psycopg.connect(warehouse, options=ETL) as writer:
        publish(
            writer, predecessor, 1, data_for_months(months, invoices=1000), tmp_path
        )
    if mode.startswith("016"):
        install(warehouse)
        initialize(warehouse, predecessor)

    samples = []
    with psycopg.connect(warehouse, options=ETL) as writer:
        for correction in range(1, 5):
            control = gold_control(
                store,
                clock,
                f"{correction:032x}",
                generation=correction,
                predecessor=predecessor.fingerprint,
            )
            data = data_for_months(months, invoices=1000, correction=correction)
            # Keep revision timestamps fixed for unaffected invoices.
            original = data["facts"]["fact_factura"].rows
            data["facts"]["fact_factura"] = Rows(
                "fact_factura",
                *original[:100],
                *(
                    (*row[:-2], datetime(2026, 11, 1, 10), row[-1])
                    for row in original[100:]
                ),
            )
            start = perf_counter()
            result = publish(
                writer,
                control,
                correction + 1,
                data,
                tmp_path,
                enabled=mode == "016-enabled",
            )
            samples.append(perf_counter() - start)
            assert result["status"] == "PUBLISHED"
            assert all(
                result["changes"][table] == {"inserted": 0, "updated": 100}
                for table in ("fact_factura", "fact_ventas", "fact_pagos")
            )
            predecessor = control

    if mode == "016-enabled":
        audit(warehouse)
    if mode.startswith("016"):
        with psycopg.connect(warehouse) as admin:
            sizes = admin.execute("""
                SELECT relname, pg_table_size(oid), pg_indexes_size(oid),
                       pg_total_relation_size(oid)
                FROM pg_class
                WHERE relnamespace = 'dw_product_monthly'::regnamespace
                    AND relkind = 'r'
                ORDER BY 1
            """).fetchall()
        print(f"{mode} sizes (table, indexes, total bytes): {sizes}")
    print(
        f"{mode} seconds: {[round(s, 6) for s in samples]}, "
        f"median {median(samples):.6f}"
    )
