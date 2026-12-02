"""Pseudonymize customer identifiers for analytical processing."""

import hashlib
import hmac
import json

from pyspark.sql import functions as F

from pipelines.gold.dimensions import require_unique


def customer_hash_function(secret):
    if not isinstance(secret, bytes) or len(secret) < 32:
        raise ValueError("Invalid customer pseudonymization key")

    @F.udf("string")
    def customer_hash(document_type, document_number):
        if document_type is None or document_number is None:
            return None

        payload = json.dumps(
            [document_type, document_number],
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")

        return hmac.new(
            secret,
            payload,
            hashlib.sha256,
        ).hexdigest()

    return customer_hash


def build_customer_dimension(customers, secret):
    customer_hash = customer_hash_function(secret)

    result = customers.select(
        customer_hash(
            F.col("tipo_documento"),
            F.col("numero_documento"),
        ).alias("cliente_hash"),
        "cod_municipio_dane",
        "genero",
    )

    if result.filter(F.col("cliente_hash").isNull()).limit(1).count():
        raise ValueError("Missing customer identity")

    return require_unique(
        result,
        ["cliente_hash"],
        "dim_cliente",
    )
