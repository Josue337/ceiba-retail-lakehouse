import json
from pathlib import Path


def test_inspected_schema_and_business_keys():
    path = Path(__file__).parents[2] / "pipelines/bronze/historical_schema.json"
    contracts = json.loads(path.read_text())
    assert len(contracts) == 14
    invoice = ["cod_tienda", "prefijo", "numero"]
    assert contracts["factura"]["business_key"] == invoice
    assert contracts["detalle_factura"]["business_key"] == [*invoice, "linea"]
    assert contracts["pago_factura"]["business_key"] == [*invoice, "secuencia"]
    assert contracts["cliente"]["business_key"] == [
        "tipo_documento",
        "numero_documento",
    ]
    for table in contracts.values():
        names = [f["name"] for f in table["fields"]]
        assert len(names) == len(set(names))
        assert set(table["business_key"]) <= set(names)
        for field in table["fields"]:
            if field["postgres_type"].startswith("numeric"):
                assert field["spark_type"] == field["postgres_type"].replace(
                    "numeric", "decimal"
                )
