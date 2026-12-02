"""Physical PostgreSQL rollback, commit recovery and API privilege tests."""

from datetime import date, datetime
from decimal import Decimal

import psycopg
import pytest

from pipelines.common.control_store import ControlStore
from pipelines.common.publication_control import LEASE_SECONDS
from pipelines.gold.execution import local_receipt, publish_gold, read_pointer
from pipelines.gold.loader import TABLE_COLUMNS
from tests.integration.test_phase2_local import validate_api, warehouse, warehouse_state  # noqa: F401
from tests.unit.test_phase2_publication import gold_control
from tests.unit.test_publication_control import MemoryDynamoDB


class Rows:
    """Expose the loader's row-stream contract without a Spark dependency."""

    def __init__(self, table, *rows):
        self.columns = TABLE_COLUMNS[table]
        self.rows = rows
        assert all(len(row) == len(self.columns) for row in rows)

    def count(self):
        return len(self.rows)

    def select(self, *columns):
        assert columns == self.columns
        return self

    def toLocalIterator(self, *, prefetchPartitions):
        assert not prefetchPartitions
        return iter(self.rows)


def snapshot(amount, stamp):
    day = date(2026, 8, 1)
    customer_hash = "a" * 64
    store = "TEST01"
    key = (store, "FV", 1001)
    rows = {
        "dim_fecha": (20260801, day, 2026, 8, 3, 1, 6, True, False, None),
        "dim_hora": (600, 10, 0, "Manana"),
        "dim_tienda": (
            store,
            "Tienda",
            "Supermercado",
            "Z",
            "Zona",
            "11001",
            "Bogota",
            "Bogota DC",
            "Andina",
            None,
            None,
            None,
            "A",
            day,
            None,
        ),
        "dim_producto": (
            "SKU",
            "Producto",
            "CC",
            "Categoria",
            None,
            "M",
            "Marca",
            False,
            "UND",
            False,
            Decimal("0.00"),
            True,
        ),
        "dim_cliente": (customer_hash, "11001", "F"),
        "dim_canal": ("C", "Tienda", False),
        "dim_medio_pago": ("P", "Efectivo", "EFECTIVO"),
        "dim_horario_tienda": (store, 6, day, None, "08:00", "20:00", False),
        "fact_factura": (
            *key,
            20260801,
            600,
            "C",
            customer_hash,
            amount,
            Decimal("0"),
            Decimal("0"),
            amount,
            "E",
            stamp,
            "02",
        ),
        "fact_ventas": (
            *key,
            1,
            "SKU",
            Decimal("1.000"),
            amount,
            Decimal("0"),
            Decimal("0"),
            amount,
        ),
        "fact_pagos": (*key, 1, "P", amount, None, None),
        "fact_metas": (store, day, Decimal("75000")),
    }
    return {
        "dimensions": {t: Rows(t, v) for t, v in rows.items() if t.startswith("dim_")},
        "facts": {t: Rows(t, v) for t, v in rows.items() if t.startswith("fact_")},
    }


def audit_state(dsn):
    with psycopg.connect(dsn) as connection, connection.cursor() as cursor:
        pointer = read_pointer(cursor)
        cursor.execute("SELECT count(*) FROM dw.etl_publicaciones")
        return pointer, cursor.fetchone()[0]


def test_physical_rollback_recovery_and_api_role(warehouse, tmp_path, monkeypatch):  # noqa: F811
    store = ControlStore(MemoryDynamoDB(), "gold-control", stage="gold")
    clock = [1000]
    first = gold_control(store, clock, "a" * 32)

    def receipt(ref, body):
        return local_receipt(tmp_path, ref, body)

    def run(control, generation, verify=lambda: None, save=receipt):
        amount = Decimal("50000.00") + Decimal("0.02") * (generation - 1)
        silver = {"generation": generation, "fingerprint": str(generation) * 64}
        with psycopg.connect(warehouse, options="-c role=ceiba_etl") as connection:
            return publish_gold(
                connection,
                control,
                lambda: (silver, None),
                lambda _: snapshot(amount, datetime(2026, 8, generation, 10)),
                verify,
                save,
            )

    first_result = run(first, 1)
    before = warehouse_state(warehouse)
    audit = audit_state(warehouse)
    current = store.read("CURRENT")
    assert audit[1] == 1 and first_result["status"] == "PUBLISHED"

    def next_attempt(owner):
        return gold_control(
            store, clock, owner, generation=1, predecessor=first.fingerprint
        )

    def write_then_fail():
        raise RuntimeError("induced failure after differential writes")

    with pytest.raises(RuntimeError, match="induced failure"):
        run(next_attempt("b" * 32), 2, verify=write_then_fail)
    assert warehouse_state(warehouse) == before
    assert audit_state(warehouse) == audit
    assert store.read("CURRENT") == current
    validate_api(monkeypatch, warehouse, Decimal("50000.00"))

    def lose_receipt(*_):
        raise RuntimeError("induced failure after PostgreSQL commit")

    clock[0] += LEASE_SECONDS + 1
    with pytest.raises(RuntimeError, match="after PostgreSQL commit"):
        run(next_attempt("c" * 32), 2, save=lose_receipt)
    committed = warehouse_state(warehouse)
    assert committed[:3] == before[:3]
    assert committed[3:] == (Decimal("50000.02"),) * 3
    assert store.read("CURRENT") == current

    clock[0] += LEASE_SECONDS + 1
    recovery = run(next_attempt("d" * 32), 2)
    assert recovery["status"] == "RECOVERED"
    assert recovery["execution_id"] == "c" * 32
    assert warehouse_state(warehouse) == committed
    assert audit_state(warehouse)[1] == 2
    assert store.read("CURRENT")["CURRENT"]["generation"] == 2
    validate_api(monkeypatch, warehouse, Decimal("50000.02"))

    with psycopg.connect(warehouse, options="-c role=ceiba_api") as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("SELECT cliente_hash FROM dw.dim_cliente")
        conn.rollback()
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("UPDATE dw.fact_factura SET total = 0")
