"""Create secure PostgreSQL connections for warehouse loading."""

import json
from pathlib import Path

import psycopg

REQUIRED_FIELDS = frozenset(
    {
        "host",
        "port",
        "dbname",
        "username",
        "password",
        "sslmode",
        "channel_binding",
    }
)


def validate_secret(secret):
    if not isinstance(secret, dict):
        raise ValueError("Invalid warehouse secret")

    if not REQUIRED_FIELDS.issubset(secret):
        raise ValueError("Incomplete warehouse secret")

    for field in REQUIRED_FIELDS - {"port"}:
        value = secret[field]

        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"Invalid connection field: {field}")

    if str(secret["port"]) != "5432":
        raise ValueError("Unexpected PostgreSQL port")

    if secret["dbname"] != "ceiba_dw":
        raise ValueError("Unexpected warehouse database")

    if secret["username"] != "ceiba_etl":
        raise ValueError("Unexpected warehouse role")

    if secret["sslmode"] != "verify-full":
        raise ValueError("Full TLS verification is required")

    if secret["channel_binding"] != "require":
        raise ValueError("Channel binding is required")

    return secret


def read_secret(secrets_client, secret_id, *, version_id):
    response = secrets_client.get_secret_value(SecretId=secret_id, VersionId=version_id)
    if response.get("VersionId") != version_id:
        raise ValueError("Unexpected warehouse secret version")

    if "SecretString" not in response:
        raise ValueError("Expected a JSON warehouse secret")

    try:
        secret = json.loads(response["SecretString"])
    except (TypeError, ValueError):
        raise ValueError("Invalid warehouse secret JSON") from None

    return validate_secret(secret)


def connect_warehouse(secret, ca_path):
    secret = validate_secret(secret)

    if not Path(ca_path).is_file():
        raise ValueError("Trusted CA certificate file is missing")

    return psycopg.connect(
        host=secret["host"],
        port=5432,
        dbname=secret["dbname"],
        user=secret["username"],
        password=secret["password"],
        sslmode="verify-full",
        sslrootcert=str(ca_path),
        channel_binding="require",
        connect_timeout=15,
        application_name="ceiba-gold-etl",
        autocommit=False,
    )
