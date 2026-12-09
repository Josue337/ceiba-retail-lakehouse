"""Validate an independently approved September reception and publish Landing."""

import csv
import hashlib
import io
import json
import time
from dataclasses import dataclass
from os import environ

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from pipelines.bronze.incremental_manifest import validate_sha256, validate_version_id
from pipelines.bronze.incremental_reader import read_versioned_object
from pipelines.common.manifest import reject_duplicate_keys, reject_nonfinite
from pipelines.common.publication_identity import require_hex
from pipelines.ingestion.incremental_publication import Destination, publish
from pipelines.ingestion.incremental_source import (
    BRONZE_SCHEMA,
    IngestionError,
    canonical_json,
    digest,
    september_authorization,
    september_effective_contract,
)
from pipelines.ingestion.september_contract import (
    MAX_SOURCE_BYTES,
    SEPTEMBER,
    SEPTEMBER_CONTRACT,
    SEPTEMBER_VERSION,
    convert_rows,
    validate_profile,
)

ROOT = "manifests/september-workflow"
FILES = SEPTEMBER_CONTRACT["files"]
MAX_GATE_BYTES = 64 * 1024
STREAM_CHUNK_BYTES = 64 * 1024
READ_CHUNK_BYTES = 256 * 1024
CLIENT = Config(connect_timeout=5, read_timeout=45, retries={"total_max_attempts": 1})


class _HashedBoundedStream(io.RawIOBase):
    """Stream acotado que calcula SHA-256 y valida BOM sin retener el archivo."""

    def __init__(self, body, expected_size: int) -> None:
        self._body = body
        self._expected_size = expected_size
        self._hasher = hashlib.sha256()
        self.total = 0
        self._prefix = bytearray()
        self._prefix_pos = 0

    def readable(self) -> bool:
        return True

    def check_bom(self, encoding: str) -> None:
        while len(self._prefix) < 3:
            chunk = self._body.read(3 - len(self._prefix))
            if not chunk:
                break
            self.total += len(chunk)
            if self.total > self._expected_size:
                raise ValueError("Incomplete S3 object content")
            self._hasher.update(chunk)
            self._prefix.extend(chunk)
        has_bom = bytes(self._prefix).startswith(b"\xef\xbb\xbf")
        if has_bom != (encoding == "UTF-8-SIG"):
            raise ValueError("September CSV BOM mismatch")

    def readinto(self, target) -> int:
        if not target:
            return 0
        if self._prefix_pos < len(self._prefix):
            available = len(self._prefix) - self._prefix_pos
            take = min(len(target), available)
            target[:take] = self._prefix[self._prefix_pos : self._prefix_pos + take]
            self._prefix_pos += take
            if self._prefix_pos == len(self._prefix):
                self._prefix.clear()
                self._prefix_pos = 0
            return take
        chunk = self._body.read(len(target))
        if not chunk:
            return 0
        size = len(chunk)
        if size > len(target):
            raise ValueError("Unexpected stream read size")
        self.total += size
        if self.total > self._expected_size:
            raise ValueError("Incomplete S3 object content")
        self._hasher.update(chunk)
        target[:size] = chunk
        return size

    def hexdigest(self) -> str:
        return self._hasher.hexdigest()


@dataclass(frozen=True)
class _SourceReader:
    """Lector diferido de un único objeto sin capturar buffers en closures."""

    s3: object
    bucket: str
    owner: str
    key: str
    version_id: str
    sha256: str
    size_bytes: int

    def __call__(self) -> bytearray:
        return _read_bounded_versioned_object(
            self.s3,
            bucket=self.bucket,
            owner=self.owner,
            key=self.key,
            version_id=self.version_id,
            sha256=self.sha256,
            expected_size=self.size_bytes,
        )


@dataclass(frozen=True)
class _ValidatedSource:
    """Metadatos validados de una fuente sin retener su contenido en RAM."""

    name: str
    format: str
    size_bytes: int
    sha256: str
    records: int
    encoding: str
    load_content: _SourceReader

    def metadata(self) -> dict:
        return {
            "name": self.name,
            "format": self.format,
            "encoding": self.encoding,
            "size_bytes": self.size_bytes,
            "records": self.records,
            "sha256": self.sha256,
        }


@dataclass(frozen=True)
class _ValidatedBatch:
    """Descriptor de lote validado en streaming compatible con publish()."""

    batch_id: str
    source_period: str
    contract_version: str
    contract_sha256: str
    files: tuple[_ValidatedSource, ...]
    regional_profile: dict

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
            "regional_profile": self.regional_profile,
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
                "bytes": sum(source.size_bytes for source in self.files),
                "records": sum(source.records for source in self.files),
            },
        }


def _regional_csv_rows(text_stream, filename: str):
    """Iterar filas CSV en streaming aplicando las reglas exactas del contrato."""
    spec = FILES[filename]
    try:
        rows = csv.reader(
            text_stream, delimiter=SEPTEMBER_CONTRACT["delimiter"], strict=True
        )
        if next(rows, None) != spec["headers"]:
            raise ValueError("September CSV header mismatch")
        for row in rows:
            if len(row) != len(spec["headers"]) or any(
                any(char in value for char in ("\r", "\n", "\x00")) for value in row
            ):
                raise ValueError("Invalid September CSV shape")
            yield row
    except UnicodeError:
        raise ValueError("Invalid September CSV encoding") from None
    except csv.Error:
        raise ValueError("Invalid September CSV syntax") from None


def _open_verified_object(
    s3,
    *,
    bucket: str,
    owner: str,
    key: str,
    version_id: str,
    expected_size: int,
):
    response = s3.get_object(
        Bucket=bucket,
        Key=key,
        VersionId=version_id,
        ExpectedBucketOwner=owner,
    )
    body = response["Body"]
    try:
        if response.get("VersionId") != version_id:
            raise ValueError("S3 object version mismatch")
        if response.get("ServerSideEncryption") != "AES256":
            raise ValueError("Unexpected S3 encryption")
        size = response.get("ContentLength")
        if type(size) is not int or not 0 <= size <= MAX_SOURCE_BYTES:
            raise ValueError("Invalid S3 object size")
        if size != expected_size:
            raise ValueError("S3 object size mismatch")
        return body, size
    except Exception:
        body.close()
        raise


def _validate_source_stream(
    s3,
    *,
    bucket: str,
    owner: str,
    key: str,
    version_id: str,
    sha256: str,
    expected_size: int,
    name: str,
    spec: dict,
    fields: list[dict],
    profile: dict,
) -> int:
    """Validar integridad, codificación, esquema y conteo en streaming."""
    validate_version_id(version_id)
    validate_sha256(sha256)
    body, size = _open_verified_object(
        s3,
        bucket=bucket,
        owner=owner,
        key=key,
        version_id=version_id,
        expected_size=expected_size,
    )
    try:
        raw = _HashedBoundedStream(body, size)
        raw.check_bom(profile["encoding"])
        count = 0
        with io.BufferedReader(raw, buffer_size=STREAM_CHUNK_BYTES) as buffered:
            with io.TextIOWrapper(
                buffered, encoding=profile["encoding"], newline=""
            ) as text:
                for _ in convert_rows(
                    _regional_csv_rows(text, name), spec, fields, profile
                ):
                    count += 1
        if raw.total != size or body.read(1):
            raise ValueError("Incomplete S3 object content")
        if raw.hexdigest() != sha256:
            raise ValueError("SHA-256 checksum mismatch")
        return count
    finally:
        body.close()


def _read_bounded_versioned_object(
    s3,
    *,
    bucket: str,
    owner: str,
    key: str,
    version_id: str,
    sha256: str,
    expected_size: int,
) -> bytearray:
    """Leer un único objeto en un bytearray exacto evitando picos duplicados."""
    validate_version_id(version_id)
    validate_sha256(sha256)
    body, size = _open_verified_object(
        s3,
        bucket=bucket,
        owner=owner,
        key=key,
        version_id=version_id,
        expected_size=expected_size,
    )
    try:
        buf = bytearray(size)
        offset = 0
        hasher = hashlib.sha256()
        while offset < size:
            chunk = body.read(min(READ_CHUNK_BYTES, size - offset))
            if not chunk:
                raise ValueError("Incomplete S3 object content")
            end = offset + len(chunk)
            if end > size:
                raise ValueError("Incomplete S3 object content")
            buf[offset:end] = chunk
            hasher.update(chunk)
            offset = end
        if body.read(1):
            raise ValueError("Incomplete S3 object content")
        if hasher.hexdigest() != sha256:
            raise ValueError("SHA-256 checksum mismatch")
        return buf
    finally:
        body.close()


def exact(value, fields):
    if not isinstance(value, dict) or value.keys() != set(fields.split()):
        raise ValueError("Unexpected workflow fields")
    return value


def gate_path(execution, stage):
    return f"{ROOT}/{require_hex(execution, 32, 'workflow name')}/{stage}.json"


def gate_document(raw, execution, revision, stage, fields, *, now):
    doc = json.loads(
        raw, object_pairs_hook=reject_duplicate_keys, parse_constant=reject_nonfinite
    )
    exact(doc, f"execution revision stage expires_at {fields}")
    if (
        (doc["execution"], doc["revision"], doc["stage"])
        != (execution, revision, stage)
        or type(doc["expires_at"]) is not int
        or not now < doc["expires_at"] <= now + 10_800
    ):
        raise ValueError("Invalid or expired workflow approval")
    return doc


def ingest(s3, table, destination, revision, execution, request, *, now=None):
    ref = exact(
        exact(request, "authorization")["authorization"], "key version_id sha256"
    )
    if ref["key"] != gate_path(execution, "start"):
        raise ValueError("Invalid start approval path")
    raw = read_versioned_object(
        s3,
        bucket=destination.bucket,
        owner=destination.owner,
        **ref,
        max_bytes=MAX_GATE_BYTES,
    )
    approval = gate_document(
        raw,
        execution,
        revision,
        "start",
        "candidate versions reception launch_bronze",
        now=time.time() if now is None else now,
    )
    candidate = exact(
        approval["candidate"],
        "stage schema_version batch_id source_period contract_version contract_sha256"
        " files regional_profile",
    )
    if (
        candidate["batch_id"] != SEPTEMBER
        or type(approval["launch_bronze"]) is not bool
        or not isinstance(candidate["files"], list)
        or len(candidate["files"]) != len(FILES)
        or not isinstance(approval["versions"], dict)
        or set(approval["versions"]) != set(FILES)
    ):
        raise ValueError("Invalid September intake inventory")
    schema = json.loads(BRONZE_SCHEMA.read_bytes())
    reception = require_hex(approval["reception"], 32, "reception identifier")
    profile = validate_profile(candidate["regional_profile"])
    contract_hash = digest(canonical_json(september_effective_contract(schema)))
    if (
        candidate["stage"] != "landing-batch-authorization"
        or candidate["schema_version"] != "1.0.0"
        or candidate["source_period"] != SEPTEMBER_CONTRACT["source_period"]
        or candidate["contract_version"] != SEPTEMBER_VERSION
        or candidate["contract_sha256"] != contract_hash
    ):
        raise ValueError("September authorization uses a different contract")
    indexed = {}
    # Validate every reference before reading any source object.
    for item in candidate["files"]:
        exact(item, "name format encoding size_bytes records sha256")
        name = item["name"]
        if (
            name not in FILES
            or name in indexed
            or item["format"] != "csv"
            or item["encoding"] != profile["encoding"]
            or type(item["size_bytes"]) is not int
            or not 0 < item["size_bytes"] <= MAX_SOURCE_BYTES
            or type(item["records"]) is not int
            or item["records"] < 0
        ):
            raise ValueError("Invalid September source metadata")
        validate_version_id(approval["versions"][name])
        require_hex(item["sha256"], 64, "source digest")
        indexed[name] = item

    sources = []
    for name in sorted(FILES):
        item, spec = indexed[name], FILES[name]
        source_key = f"reception/september/{reception}/{name}"
        source_version = approval["versions"][name]
        count = _validate_source_stream(
            s3,
            bucket=destination.bucket,
            owner=destination.owner,
            key=source_key,
            version_id=source_version,
            sha256=item["sha256"],
            expected_size=item["size_bytes"],
            name=name,
            spec=spec,
            fields=schema[spec["table"]]["fields"],
            profile=profile,
        )
        if count != item["records"]:
            raise ValueError("September source count differs from approval")
        sources.append(
            _ValidatedSource(
                name=name,
                format="csv",
                size_bytes=item["size_bytes"],
                sha256=item["sha256"],
                records=count,
                encoding=profile["encoding"],
                load_content=_SourceReader(
                    s3=s3,
                    bucket=destination.bucket,
                    owner=destination.owner,
                    key=source_key,
                    version_id=source_version,
                    sha256=item["sha256"],
                    size_bytes=item["size_bytes"],
                ),
            )
        )
    batch = _ValidatedBatch(
        SEPTEMBER,
        SEPTEMBER_CONTRACT["source_period"],
        SEPTEMBER_VERSION,
        contract_hash,
        tuple(sources),
        profile,
    )
    if september_authorization(batch.identity()) != candidate:
        raise ValueError("September capture differs from approval")
    auth_digest = hashlib.sha256(canonical_json(candidate)).hexdigest()
    if now is None and approval["expires_at"] <= time.time():
        raise ValueError("Workflow approval expired during validation")
    result = publish(
        batch, destination, s3, table, approval_sha256=auth_digest, scoped_lookup=True
    )
    return {
        "landing": {
            field: result[field]
            for field in (
                "manifest_key",
                "manifest_version_id",
                "manifest_sha256",
            )
        },
        "batch_sha256": result["batch_sha256"],
        "authorization_sha256": auth_digest,
        "launch_bronze": approval["launch_bronze"],
    }


def handler(event, _context):
    try:
        exact(event, "execution request")
        s3 = boto3.client("s3", config=CLIENT)
        table = boto3.resource("dynamodb", config=CLIENT).Table(
            environ["LANDING_TABLE"]
        )
        destination = Destination(environ["BUCKET"], environ["BUCKET_OWNER"])
        return ingest(
            s3,
            table,
            destination,
            environ["REVISION"],
            event["execution"],
            event["request"],
        )
    except (
        ValueError,
        KeyError,
        TypeError,
        IngestionError,
        BotoCoreError,
        ClientError,
    ):
        raise RuntimeError(
            "September intake rejected or publication unavailable"
        ) from None
