"""Validation helpers for incremental Landing manifests."""

import hashlib
import re

ALLOWED_BATCHES = frozenset({"01", "02"})
CONTRACT_VERSION = "1.0.0"

EXPECTED_FILES = {
    "01": frozenset(
        {
            "clientes.csv",
            "facturas.csv",
            "detalle_factura.csv",
            "pagos_factura.csv",
        }
    ),
    "02": frozenset(
        {
            "clientes.jsonl",
            "ventas.jsonl",
        }
    ),
}


def validate_batch_id(batch_id: str) -> None:
    """Reject unsupported batches before accessing source data."""
    if batch_id not in ALLOWED_BATCHES:
        raise ValueError("Unsupported incremental batch")


def expected_manifest_key(batch_id: str) -> str:
    """Return the agreed Landing manifest location."""
    validate_batch_id(batch_id)
    return f"artifacts/manifests/incremental/lote={batch_id}/_published.json"


def validate_sha256(value: str) -> None:
    """Validate a lowercase hexadecimal SHA-256 digest."""
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
        raise ValueError("Invalid SHA-256 digest")


def verify_checksum(content: bytes, expected: str) -> None:
    """Reject content that does not match its expected checksum."""
    validate_sha256(expected)
    actual = hashlib.sha256(content).hexdigest()
    if actual != expected:
        raise ValueError("SHA-256 checksum mismatch")
