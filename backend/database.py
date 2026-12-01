"""Secure read-only warehouse connections."""

import json
import os
from pathlib import Path

import boto3
import psycopg


def connect_database():
    secret_id = os.environ["NEON_API_SECRET_ID"]

    client = boto3.client(
        "secretsmanager",
        region_name=os.environ.get("AWS_REGION", "us-east-2"),
    )

    response = client.get_secret_value(SecretId=secret_id)

    secret = json.loads(response["SecretString"])

    required = {
        "host",
        "port",
        "dbname",
        "username",
        "password",
        "sslmode",
        "channel_binding",
    }

    if not required.issubset(secret):
        raise ValueError("Incomplete database configuration")

    if secret["username"] != "ceiba_api":
        raise ValueError("Unexpected database role")

    if secret["dbname"] != "ceiba_dw":
        raise ValueError("Unexpected database name")

    if str(secret["port"]) != "5432":
        raise ValueError("Unexpected database port")

    if secret["sslmode"] != "verify-full":
        raise ValueError("Full TLS verification required")

    if secret["channel_binding"] != "require":
        raise ValueError("Channel binding required")

    ca_path = os.environ.get(
        "NEON_CA_PATH",
        "/etc/ssl/certs/ca-certificates.crt",
    )

    if not Path(ca_path).is_file():
        raise ValueError("Trusted CA file is missing")

    return psycopg.connect(
        host=secret["host"],
        port=5432,
        dbname=secret["dbname"],
        user=secret["username"],
        password=secret["password"],
        sslmode="verify-full",
        sslrootcert=ca_path,
        channel_binding="require",
        connect_timeout=10,
        application_name="ceiba-retail-api",
        options=("-c default_transaction_read_only=on -c statement_timeout=10000"),
    )
