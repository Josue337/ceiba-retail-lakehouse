"""Validate Gold transformations using synthetic Silver data."""

import hashlib
import hmac
import secrets
from datetime import date, datetime
from decimal import Decimal

import pytest

pytest.importorskip("pyspark")

from pyspark.sql import SparkSession  # noqa: E402

from pipelines.gold.pipeline import prepare_gold  # noqa: E402


@pytest.fixture(scope="module")
def spark():
    session = (
        SparkSession.builder.master("local[2]")
        .appName("ceiba-gold-integration")
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.sql.ansi.enabled", "true")
        .config("spark.sql.shuffle.partitions", "2")
        .getOrCreate()
    )

    session.sparkContext.setLogLevel("ERROR")

    yield session

    session.stop()


def build_silver(spark):
    def frame(*rows):
        return spark.createDataFrame(list(rows))

    tables = {
        "tienda": frame(
            {
                "cod_tienda": "TEST01",
                "nombre": "Synthetic store",
                "formato": "Supermercado",
                "cod_zona": "Z01",
                "cod_municipio_dane": "11001",
                "latitud": Decimal("4.650000"),
                "longitud": Decimal("-74.050000"),
                "area_venta_m2": Decimal("500.00"),
                "estado": "A",
                "fecha_apertura": date(2025, 1, 1),
                "fecha_cierre": date(2026, 12, 31),
            }
        ),
        "zona_comercial": frame(
            {
                "cod_zona": "Z01",
                "nombre": "Zona de prueba",
            }
        ),
        "producto": frame(
            {
                "sku": "SKU001",
                "descripcion": "Synthetic product",
                "cod_categoria": "C02",
                "cod_marca": "M01",
                "unidad_medida": "UND",
                "es_granel": False,
                "tarifa_iva": Decimal("0.00"),
                "activo": True,
            }
        ),
        "categoria": frame(
            {
                "cod_categoria": "C01",
                "cod_categoria_padre": None,
                "nombre": "Categoria principal",
            },
            {
                "cod_categoria": "C02",
                "cod_categoria_padre": "C01",
                "nombre": "Subcategoria",
            },
        ),
        "marca": frame(
            {
                "cod_marca": "M01",
                "nombre": "Marca de prueba",
                "es_marca_propia": True,
            }
        ),
        "canal_venta": frame(
            {
                "cod_canal": "C01",
                "nombre": "Presencial",
                "es_digital": False,
            }
        ),
        "medio_pago": frame(
            {
                "cod_medio_pago": "P01",
                "nombre": "Efectivo",
                "tipo": "EFECTIVO",
            }
        ),
        "horario_tienda": frame(
            {
                "cod_tienda": "TEST01",
                "dia_semana": 1,
                "vigente_desde": date(2025, 1, 1),
                "vigente_hasta": date(2026, 12, 31),
                "hora_apertura": "08:00:00",
                "hora_cierre": "20:00:00",
                "es_24h": False,
            }
        ),
        "cliente": frame(
            {
                "tipo_documento": "CC",
                "numero_documento": "000123",
                "cod_municipio_dane": "11001",
                "genero": "F",
            }
        ),
    }

    catalogs = {
        "festivos_colombia": frame(
            {
                "fecha": date(2026, 1, 1),
                "nombre_del_festivo": "Ano nuevo",
            }
        ),
        "divipola_geografia": frame(
            {
                "codigo_municipio": "11001",
                "nombre_municipio": "Bogota",
                "nombre_departamento": "Bogota DC",
                "region": "Andina",
            }
        ),
        "metas_venta": frame(
            {
                "codigo_tienda": "TEST01",
                "mes": date(2026, 7, 1),
                "meta_venta": Decimal("1000000.00"),
            },
            {
                "codigo_tienda": "UNKNOWN",
                "mes": date(2026, 7, 1),
                "meta_venta": Decimal("500000.00"),
            },
        ),
    }

    invoice_key = {
        "cod_tienda": "TEST01",
        "prefijo": "FV",
        "numero": 1001,
    }

    families = {
        "factura": frame(
            {
                **invoice_key,
                "fecha_hora": datetime(2026, 7, 2, 2, 30),
                "cliente_tipo_doc": "CC",
                "cliente_num_doc": "000123",
                "cod_canal": "C01",
                "subtotal": Decimal("50000.00"),
                "descuento": Decimal("0.00"),
                "iva": Decimal("0.00"),
                "total": Decimal("50000.00"),
                "estado": "E",
                "updated_at": datetime(2026, 7, 2, 3, 0),
                "_lote": "01",
            }
        ),
        "detalle_factura": frame(
            {
                **invoice_key,
                "linea": 1,
                "sku": "SKU001",
                "cantidad": Decimal("2.000"),
                "precio_unitario": Decimal("25000.00"),
                "descuento_linea": Decimal("0.00"),
                "iva_linea": Decimal("0.00"),
                "total_linea": Decimal("50000.00"),
            }
        ),
        "pago_factura": frame(
            {
                **invoice_key,
                "secuencia": 1,
                "cod_medio_pago": "P01",
                "valor": Decimal("50000.00"),
                "franquicia": "TEST",
                "cuotas": 1,
            }
        ),
    }

    return {
        "clean_non_family_tables": tables,
        "catalogs": catalogs,
        "final_family_tables": families,
        "publication_ready": True,
        "family_publication_ready": True,
    }


def test_gold_integration(spark):
    silver = build_silver(spark)
    secret = secrets.token_bytes(32)

    gold = prepare_gold(
        spark,
        silver,
        secret,
        timestamp_basis="utc",
    )

    dimensions = gold["dimensions"]
    facts = gold["facts"]

    assert len(dimensions) == 8
    assert len(facts) == 4

    expected_counts = {
        "dim_fecha": 730,
        "dim_hora": 1440,
        "dim_tienda": 1,
        "dim_producto": 1,
        "dim_cliente": 1,
        "dim_canal": 1,
        "dim_medio_pago": 1,
        "dim_horario_tienda": 1,
        "fact_factura": 1,
        "fact_ventas": 1,
        "fact_pagos": 1,
        "fact_metas": 1,
    }

    for name, frame in {**dimensions, **facts}.items():
        assert frame.count() == expected_counts[name]
        print(f"{name}: OK")

    holiday = dimensions["dim_fecha"].filter("fecha_id = 20260101").first()

    assert holiday.es_festivo is True

    product = dimensions["dim_producto"].first()

    assert product.categoria_padre == "Categoria principal"
    assert product.es_marca_propia is True

    customer = dimensions["dim_cliente"].first()
    invoice = facts["fact_factura"].first()

    expected_hash = hmac.new(
        secret,
        b'["CC","000123"]',
        hashlib.sha256,
    ).hexdigest()

    assert customer.cliente_hash == expected_hash
    assert invoice.cliente_hash == expected_hash

    assert "numero_documento" not in customer.asDict()
    assert "tipo_documento" not in customer.asDict()

    assert invoice.fecha_id == 20260701
    assert invoice.hora_id == 1290
    assert invoice.estado == "E"

    sale = facts["fact_ventas"].first()
    payment = facts["fact_pagos"].first()

    assert invoice.total == Decimal("50000.00")
    assert sale.total_linea == invoice.total
    assert payment.valor == invoice.total

    unmatched = gold["audit"]["unmatched_targets"].collect()

    assert len(unmatched) == 1
    assert unmatched[0].cod_tienda == "UNKNOWN"

    assert gold["publication_ready"] is False

    print("Gold integration: OK")


@pytest.mark.parametrize(
    "silver",
    [
        {"publication_ready": False},
        {
            "publication_ready": True,
            "family_publication_ready": False,
        },
    ],
)
def test_reject_unapproved_silver(spark, silver):
    with pytest.raises(ValueError):
        prepare_gold(
            spark,
            silver,
            secrets.token_bytes(32),
            timestamp_basis="utc",
        )
