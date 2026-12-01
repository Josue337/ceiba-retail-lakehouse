"""Validate and fingerprint the original incremental files without AWS."""

import csv
import hashlib
import io
import json
import os
import stat
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

BATCHES = ("lote_01", "lote_02")
CONTRACT = Path(__file__).with_name("schemas") / "incremental_landing_contract.json"
BRONZE_SCHEMA = Path(__file__).parents[1] / "bronze" / "historical_schema.json"


class IngestionError(Exception):
    """A safe error code and, optionally, an authorized file name."""

    def __init__(self, code: str, filename: str | None = None):
        self.code = code
        super().__init__(f"{code}: {filename}" if filename else code)


def canonical_json(data: dict) -> bytes:
    return json.dumps(
        data, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    ).encode("utf-8")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class Source:
    name: str
    format: str
    content: bytes
    sha256: str
    records: int
    nested_records: dict[str, int]

    def metadata(self) -> dict:
        metadata = {
            "name": self.name,
            "format": self.format,
            "encoding": "UTF-8",
            "size_bytes": len(self.content),
            "records": self.records,
            "sha256": self.sha256,
        }
        if self.name == "ventas.jsonl":
            metadata["detail_records"] = self.nested_records["detalle"]
            metadata["payment_records"] = self.nested_records["pagos"]
        return metadata


@dataclass(frozen=True)
class Batch:
    batch_id: str
    source_period: str
    contract_version: str
    contract_sha256: str
    files: tuple[Source, ...]

    @property
    def number(self) -> str:
        return self.batch_id.removeprefix("lote_")

    def identity(self) -> dict:
        return {
            "batch_id": self.batch_id,
            "source_period": self.source_period,
            "contract_version": self.contract_version,
            "contract_sha256": self.contract_sha256,
            "files": [
                source.metadata()
                for source in sorted(self.files, key=lambda source: source.name)
            ],
        }

    @property
    def sha256(self) -> str:
        return digest(canonical_json(self.identity()))

    def report(self) -> dict:
        return {
            **self.identity(),
            "batch_sha256": self.sha256,
            "totals": {
                "files": len(self.files),
                "bytes": sum(len(source.content) for source in self.files),
                "records": sum(source.records for source in self.files),
            },
        }


def open_batch(root: Path, batch_id: str) -> int:
    """Open directory descriptors without following symlinks in any component."""
    path = root.absolute() / "lotes" / batch_id
    if any(part.lower() in {"..", "lote_03"} for part in path.parts):
        raise IngestionError("UNAUTHORIZED_PATH")

    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    directory = os.open(path.anchor, flags)
    try:
        for part in path.parts[1:]:
            child = os.open(part, flags, dir_fd=directory)
            os.close(directory)
            directory = child
        return directory
    except OSError:
        os.close(directory)
        raise IngestionError("INVALID_BATCH_DIRECTORY") from None


def read_source(directory: int, name: str, size: int) -> bytes:
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    try:
        with os.fdopen(os.open(name, flags, dir_fd=directory), "rb") as stream:
            before = os.fstat(stream.fileno())
            if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
                raise IngestionError("INVALID_FILE_TYPE", name)
            if before.st_size != size:
                raise IngestionError("SIZE_MISMATCH", name)
            content = stream.read(size + 1)
            after = os.fstat(stream.fileno())
    except OSError:
        raise IngestionError("UNREADABLE_FILE", name) from None
    if len(content) != size or (before.st_mtime_ns, before.st_ctime_ns) != (
        after.st_mtime_ns,
        after.st_ctime_ns,
    ):
        raise IngestionError("FILE_CHANGED_DURING_READ", name)
    return content


def column_names(schema: dict, table: str) -> list[str]:
    return [field["name"] for field in schema[table]["fields"]]


def camel(name: str) -> str:
    first, *rest = name.split("_")
    return first + "".join(part.capitalize() for part in rest)


def csv_count(stream: io.TextIOWrapper, names: list[str], name: str) -> int:
    rows = csv.reader(stream, strict=True)
    if next(rows, None) != names:
        raise IngestionError("CSV_HEADER_MISMATCH", name)
    count = 0
    for row in rows:
        if len(row) != len(names) or any(
            "\r" in value or "\n" in value or value == r"\N" for value in row
        ):
            raise IngestionError("INVALID_CSV_RECORD", name)
        count += 1
    return count


def unique_pairs(pairs: list) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError
        result[key] = value
    return result


def reject_constant(_value: str) -> None:
    raise ValueError


def matches_object(value: object, fields: set[str], arrays: set[str]) -> bool:
    return (
        isinstance(value, dict)
        and value.keys() == fields
        and all(
            not isinstance(item, (dict, list))
            for key, item in value.items()
            if key not in arrays
        )
    )


def jsonl_counts(
    stream: io.TextIOWrapper, schema: dict, spec: dict, name: str
) -> tuple[int, dict[str, int]]:
    table = spec["table"]
    children = spec.get("children", {})
    array_names = set(children)
    root_fields = set(map(camel, column_names(schema, table))) | array_names
    key = set(schema[table]["business_key"])
    child_fields = {
        array: {camel(k) for k in column_names(schema, child["table"]) if k not in key}
        for array, child in children.items()
    }
    nested = dict.fromkeys(children, 0)
    count = 0
    for line in stream:
        try:
            row = json.loads(
                line,
                parse_float=Decimal,
                parse_constant=reject_constant,
                object_pairs_hook=unique_pairs,
            )
        except (ValueError, RecursionError, ArithmeticError):
            raise IngestionError("INVALID_JSONL_RECORD", name) from None
        if not matches_object(row, root_fields, array_names):
            raise IngestionError("JSONL_FIELDS_MISMATCH", name)
        for array, fields in child_fields.items():
            items = row[array]
            if not isinstance(items, list) or any(
                not matches_object(item, fields, set()) for item in items
            ):
                raise IngestionError("INVALID_JSONL_ARRAY", name)
            nested[array] += len(items)
        count += 1
    return count, nested


def inspect_source(directory: int, name: str, spec: dict, schema: dict) -> Source:
    content = read_source(directory, name, spec["size_bytes"])
    if content.startswith(b"\xef\xbb\xbf"):
        raise IngestionError("UNEXPECTED_UTF8_BOM", name)

    try:
        with io.TextIOWrapper(io.BytesIO(content), encoding="utf-8", newline="") as f:
            if spec["format"] == "csv":
                count = csv_count(f, column_names(schema, spec["table"]), name)
                nested = {}
            else:
                count, nested = jsonl_counts(f, schema, spec, name)
    except UnicodeError:
        raise IngestionError("INVALID_UTF8", name) from None
    except csv.Error:
        raise IngestionError("INVALID_CSV_RECORD", name) from None

    if count != spec["records"] or nested != {
        array: child["records"] for array, child in spec.get("children", {}).items()
    }:
        raise IngestionError("RECORD_COUNT_MISMATCH", name)
    sha256 = digest(content)
    if sha256 != spec["sha256"]:
        raise IngestionError("SOURCE_CHECKSUM_MISMATCH", name)
    return Source(name, spec["format"], content, sha256, count, nested)


def inspect_batch(root: Path, batch_id: str) -> Batch:
    if batch_id not in BATCHES:
        raise IngestionError("UNSUPPORTED_BATCH")
    contract = json.loads(CONTRACT.read_bytes())
    schema = json.loads(BRONZE_SCHEMA.read_bytes())
    spec = contract["batches"][batch_id]
    files = spec["files"]
    directory = open_batch(root, batch_id)
    try:
        if set(os.listdir(directory)) != files.keys():
            raise IngestionError("UNEXPECTED_FILE_SET")
        sources = tuple(
            inspect_source(directory, name, files[name], schema)
            for name in sorted(files)
        )
    except OSError:
        raise IngestionError("INVALID_BATCH_DIRECTORY") from None
    finally:
        os.close(directory)

    tables = {
        file["table"]
        for batch in contract["batches"].values()
        for file in batch["files"].values()
    } | {
        child["table"]
        for batch in contract["batches"].values()
        for file in batch["files"].values()
        for child in file.get("children", {}).values()
    }
    effective_contract = {
        "landing": contract,
        "source_schema": {table: schema[table] for table in tables},
    }
    return Batch(
        batch_id,
        spec["source_period"],
        contract["version"],
        digest(canonical_json(effective_contract)),
        sources,
    )
