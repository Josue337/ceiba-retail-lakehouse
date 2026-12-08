"""Validation helpers for incremental Landing manifests."""

import json
import re
from datetime import UTC, datetime
from importlib.resources import files
from zoneinfo import ZoneInfo

from pipelines.ingestion.incremental_source import (
    IngestionError,
    canonical_json,
    digest,
    reject_constant,
    september_effective_contract,
    unique_pairs,
    verify_september_authorization,
)
from pipelines.ingestion.september_contract import (
    MAX_SOURCE_BYTES,
    SEPTEMBER,
    SEPTEMBER_CONTRACT,
    SEPTEMBER_VERSION,
    validate_profile,
)

ALLOWED_BATCHES = frozenset({"01", "02"})
OFFICIAL_BATCHES = frozenset({"lote_01", "lote_02"})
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
    "03": frozenset(SEPTEMBER_CONTRACT["files"]),
}


def validate_batch_id(batch_id: str, *, allow_september=False) -> None:
    """Validate an internal Bronze partition identifier."""
    if batch_id not in ALLOWED_BATCHES and not (allow_september and batch_id == "03"):
        raise ValueError("Unsupported incremental batch")


def batch_number(batch_id: str, *, allow_september=False) -> str:
    """Convert an official batch identifier to its partition value."""
    if batch_id not in OFFICIAL_BATCHES and not (
        allow_september and batch_id == SEPTEMBER
    ):
        raise ValueError("Unsupported official batch")

    return batch_id.removeprefix("lote_")


def expected_manifest_key(batch_id: str, *, allow_september=False) -> str:
    """Return the agreed Landing manifest location."""
    validate_batch_id(batch_id, allow_september=allow_september)

    return f"artifacts/manifests/incremental/lote={batch_id}/_published.json"


def expected_source_key(batch_id: str, filename: str, *, allow_september=False) -> str:
    """Return an authorized source object key."""
    number = batch_number(batch_id, allow_september=allow_september)

    if filename not in EXPECTED_FILES[number]:
        raise ValueError("Unexpected source file")

    return f"landing/incremental/lote={number}/{filename}"


def validate_sha256(value: str) -> None:
    """Validate a lowercase hexadecimal SHA-256 digest."""
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
        raise ValueError("Invalid SHA-256 digest")


def verify_checksum(content: bytes, expected: str) -> None:
    """Reject content that does not match its expected checksum."""
    validate_sha256(expected)

    if digest(content) != expected:
        raise ValueError("SHA-256 checksum mismatch")


def load_contract() -> tuple[dict, str]:
    """Load the effective contract from files or a Glue ZIP."""
    contract = json.loads(
        files("pipelines.ingestion")
        .joinpath("schemas", "incremental_landing_contract.json")
        .read_text(encoding="utf-8")
    )

    schema = json.loads(
        files("pipelines.bronze")
        .joinpath("historical_schema.json")
        .read_text(encoding="utf-8")
    )

    if contract["version"] != CONTRACT_VERSION:
        raise ValueError("Unsupported contract version")

    if set(contract["batches"]) != OFFICIAL_BATCHES:
        raise ValueError("Unexpected contract batches")

    tables = {
        spec["table"]
        for batch in contract["batches"].values()
        for spec in batch["files"].values()
    } | {
        child["table"]
        for batch in contract["batches"].values()
        for spec in batch["files"].values()
        for child in spec.get("children", {}).values()
    }

    effective_contract = {
        "landing": contract,
        "source_schema": {table: schema[table] for table in tables},
    }

    return contract, digest(canonical_json(effective_contract))


def load_september_contract() -> tuple[dict, str]:
    """Bind the September mapping and inventory to the operational schema."""
    schema = json.loads(
        files("pipelines.bronze")
        .joinpath("historical_schema.json")
        .read_text(encoding="utf-8")
    )
    return {
        "version": SEPTEMBER_VERSION,
        "batches": {SEPTEMBER: SEPTEMBER_CONTRACT},
    }, digest(canonical_json(september_effective_contract(schema)))


def parse_manifest(content: bytes, expected_sha256: str) -> dict:
    """Verify manifest bytes and reject invalid JSON."""
    verify_checksum(content, expected_sha256)

    try:
        manifest = json.loads(
            content.decode("utf-8"),
            object_pairs_hook=unique_pairs,
            parse_constant=reject_constant,
        )

        if not isinstance(manifest, dict):
            raise ValueError("Invalid manifest object")

        if canonical_json(manifest) != content:
            raise ValueError("Noncanonical manifest")

    except (ValueError, RecursionError):
        raise ValueError("Invalid manifest JSON") from None

    return manifest


def batch_identity(manifest: dict) -> dict:
    identity = {
        "batch_id": manifest["batch_id"],
        "source_period": manifest["source_period"],
        "contract_version": manifest["contract_version"],
        "contract_sha256": manifest["contract_sha256"],
        "files": [
            {
                key: value
                for key, value in entry.items()
                if key not in {"s3_key", "version_id"}
            }
            for entry in sorted(
                manifest["files"],
                key=lambda entry: entry["name"],
            )
        ],
    }

    if manifest["batch_id"] == SEPTEMBER:
        identity["regional_profile"] = manifest["regional_profile"]
    return identity


def calculate_batch_sha256(manifest: dict) -> str:
    """Calculate the official identity of an incremental batch."""
    return digest(canonical_json(batch_identity(manifest)))


MANIFEST_FIELDS = frozenset(
    {
        "schema_version",
        "contract_version",
        "contract_sha256",
        "batch_id",
        "source_period",
        "stage",
        "status",
        "ingested_at",
        "ingestion_date",
        "batch_sha256",
        "files",
        "totals",
    }
)

FILE_FIELDS = frozenset(
    {
        "name",
        "s3_key",
        "version_id",
        "format",
        "encoding",
        "size_bytes",
        "records",
        "sha256",
    }
)


def require_fields(value, expected):
    """Reject missing or unexpected object fields."""
    if not isinstance(value, dict) or set(value) != expected:
        raise ValueError("Unexpected object fields")


def validate_integer(value, expected):
    """Reject invalid numeric values and unexpected counts."""
    if type(value) is not int or value != expected:
        raise ValueError("Contract numeric value mismatch")


def validate_version_id(value):
    """Require a non-null S3 object version."""
    if (
        not isinstance(value, str)
        or not value.strip()
        or value == "null"
        or value != value.strip()
    ):
        raise ValueError("Invalid S3 version ID")


def validate_ingestion_time(manifest):
    """Validate UTC ingestion time and its local business date."""
    try:
        stamp = datetime.fromisoformat(manifest["ingested_at"])
    except (TypeError, ValueError):
        raise ValueError("Invalid ingestion timestamp") from None

    if stamp.utcoffset() != UTC.utcoffset(stamp):
        raise ValueError("Ingestion timestamp must use UTC")

    expected_date = stamp.astimezone(ZoneInfo("America/Bogota")).date().isoformat()

    if manifest["ingestion_date"] != expected_date:
        raise ValueError("Ingestion date mismatch")


def validate_file_entry(entry, batch_id, name, spec, encoding):
    """Validate a source reference against the approved inventory."""
    fields = FILE_FIELDS

    if name == "ventas.jsonl":
        fields = fields | {"detail_records", "payment_records"}

    require_fields(entry, fields)

    expected_values = {
        "name": name,
        "s3_key": expected_source_key(
            batch_id, name, allow_september=batch_id == SEPTEMBER
        ),
        "format": spec["format"],
        "encoding": encoding,
    }

    for field, expected in expected_values.items():
        if entry[field] != expected:
            raise ValueError(f"Source metadata mismatch: {field}")

    validate_version_id(entry["version_id"])
    validate_sha256(entry["sha256"])
    if batch_id == SEPTEMBER:
        if (
            type(entry["size_bytes"]) is not int
            or not 0 < entry["size_bytes"] <= MAX_SOURCE_BYTES
            or type(entry["records"]) is not int
            or not 0 <= entry["records"] < entry["size_bytes"]
        ):
            raise ValueError("Invalid September source size or count")
        return
    if entry["sha256"] != spec["sha256"]:
        raise ValueError("Source metadata mismatch: sha256")
    validate_integer(entry["size_bytes"], spec["size_bytes"])
    validate_integer(entry["records"], spec["records"])

    if name == "ventas.jsonl":
        validate_integer(
            entry["detail_records"],
            spec["children"]["detalle"]["records"],
        )

        validate_integer(
            entry["payment_records"],
            spec["children"]["pagos"]["records"],
        )


def validate_manifest(
    manifest, batch_id, contract, contract_sha256, *, approval_sha256=None
):
    """Validate the complete manifest against the effective contract."""
    september = batch_id == SEPTEMBER
    batch_number(batch_id, allow_september=approval_sha256 is not None)
    fields = MANIFEST_FIELDS
    if september:
        validate_sha256(approval_sha256)
        fields |= {"regional_profile", "authorization_sha256"}
    require_fields(manifest, fields)

    spec = contract["batches"][batch_id]

    expected_values = {
        "schema_version": contract["version"],
        "contract_version": contract["version"],
        "contract_sha256": contract_sha256,
        "batch_id": batch_id,
        "source_period": spec["source_period"],
        "stage": "landing",
        "status": "PUBLISHED",
    }

    for field, expected in expected_values.items():
        if manifest[field] != expected:
            raise ValueError(f"Manifest metadata mismatch: {field}")

    validate_sha256(manifest["contract_sha256"])
    validate_sha256(manifest["batch_sha256"])
    validate_ingestion_time(manifest)
    if september:
        if manifest["authorization_sha256"] != approval_sha256:
            raise ValueError("September authorization reference mismatch")
        encoding = validate_profile(manifest["regional_profile"])["encoding"]
    else:
        encoding = contract["encoding"]

    entries = manifest["files"]
    expected_names = sorted(spec["files"])

    if not isinstance(entries, list):
        raise ValueError("Invalid manifest file list")

    if len(entries) != len(expected_names):
        raise ValueError("Unexpected file count")

    for name, entry in zip(expected_names, entries, strict=True):
        validate_file_entry(
            entry,
            batch_id,
            name,
            spec["files"][name],
            encoding,
        )

    totals = manifest["totals"]

    require_fields(totals, {"files", "bytes", "records"})

    validate_integer(totals["files"], len(entries))
    validate_integer(
        totals["bytes"],
        sum(entry["size_bytes"] for entry in entries),
    )
    validate_integer(
        totals["records"],
        sum(entry["records"] for entry in entries),
    )

    if calculate_batch_sha256(manifest) != manifest["batch_sha256"]:
        raise ValueError("Batch identity mismatch")

    if september:
        try:
            verify_september_authorization(batch_identity(manifest), approval_sha256)
        except IngestionError:
            raise ValueError("September batch authorization mismatch") from None
    return manifest


def expected_bronze_counts(manifest, contract):
    """Calculate the expected row count for each Bronze table."""
    batch_id = manifest["batch_id"]
    batch_number(batch_id, allow_september=SEPTEMBER in contract["batches"])

    specs = contract["batches"][batch_id]["files"]
    counts = {}

    for entry in manifest["files"]:
        spec = specs[entry["name"]]

        counts[spec["table"]] = entry["records"]

        if entry["name"] == "ventas.jsonl":
            counts["detalle_factura"] = entry["detail_records"]
            counts["pago_factura"] = entry["payment_records"]

    return counts
