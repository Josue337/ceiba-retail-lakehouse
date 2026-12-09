"""S3 publication and DynamoDB coordination for validated Landing batches."""

import random
import re
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from botocore.exceptions import (
    BotoCoreError,
    ClientError,
    ConnectionError,
    HTTPClientError,
)

from pipelines.ingestion.incremental_source import (
    Batch,
    IngestionError,
    canonical_json,
    digest,
    verify_september_authorization,
)
from pipelines.ingestion.september_contract import SEPTEMBER, SEPTEMBER_VERSION
from pipelines.ingestion.upload_landing import checksum_base64

LEASE_SECONDS = 120
FINAL_COMMIT_MARGIN_SECONDS = 40
S3_ATTEMPTS = 4
TIMEZONE = ZoneInfo("America/Bogota")
RETRYABLE_TRANSPORT = (ConnectionError, HTTPClientError)
RETRYABLE_CODES = {
    "InternalServerError",
    "ProvisionedThroughputExceededException",
    "RequestTimeout",
    "RequestTimeoutException",
    "ServiceUnavailable",
    "SlowDown",
    "Throttling",
    "ThrottlingException",
}


def error_code(error: ClientError) -> str:
    return error.response["Error"]["Code"]


def is_retryable(error: ClientError) -> bool:
    status = error.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0)
    return status >= 500 or status == 429 or error_code(error) in RETRYABLE_CODES


def now_epoch() -> int:
    return int(time.time())


@dataclass(frozen=True)
class Destination:
    bucket: str
    owner: str

    def __post_init__(self) -> None:
        if (
            not re.fullmatch(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]", self.bucket)
            or ".." in self.bucket
            or re.fullmatch(r"[0-9]+(?:\.[0-9]+){3}", self.bucket)
            or not re.fullmatch(r"[0-9]{12}", self.owner)
        ):
            raise IngestionError("INVALID_DESTINATION_CONFIGURATION")

    def attributes(self) -> dict:
        return {"destination_bucket": self.bucket, "destination_owner": self.owner}

    def s3_args(self) -> dict:
        return {"Bucket": self.bucket, "ExpectedBucketOwner": self.owner}


class BatchControl:
    """Compare and replace one Landing item while holding its lease."""

    def __init__(self, table, batch: Batch, destination: Destination):
        self.table = table
        self.key = {"batch_id": batch.batch_id, "stage": "landing"}
        self.fingerprint = batch.sha256
        self.owner = uuid.uuid4().hex
        self.destination = destination.attributes()

    def read(self) -> dict | None:
        return self.table.get_item(Key=self.key, ConsistentRead=True).get("Item")

    def claim(self) -> dict:
        current = self.read()
        now = now_epoch()
        if not current:
            item = {
                **self.key,
                **self.destination,
                "batch_sha256": self.fingerprint,
                "status": "IN_PROGRESS",
                "ingested_at": datetime.fromtimestamp(now, UTC).isoformat(),
                "owner_token": self.owner,
                "lease_until": now + LEASE_SECONDS,
                "attempt": 1,
            }
            try:
                self.table.put_item(
                    Item=item, ConditionExpression="attribute_not_exists(batch_id)"
                )
            except ClientError as error:
                if error_code(error) != "ConditionalCheckFailedException":
                    raise
                raise IngestionError("CLAIM_RACED") from None
            return item

        if any(
            current.get(field) != value for field, value in self.destination.items()
        ):
            raise IngestionError("BATCH_DESTINATION_CONFLICT")
        if current["batch_sha256"] != self.fingerprint:
            raise IngestionError("BATCH_IDENTITY_CONFLICT")
        status = current["status"]
        if status == "PUBLISHED":
            return current
        if status == "BLOCKED":
            raise IngestionError("BATCH_BLOCKED")
        if status == "IN_PROGRESS" and current["lease_until"] > now:
            raise IngestionError("BATCH_BUSY")
        if status not in {"IN_PROGRESS", "FAILED_RETRYABLE"}:
            raise IngestionError("INVALID_BATCH_STATE")
        updated = {
            **current,
            "status": "IN_PROGRESS",
            "owner_token": self.owner,
            "lease_until": now + LEASE_SECONDS,
            "attempt": current["attempt"] + 1,
        }
        self.replace(current, updated, reclaim=True)
        return updated

    def replace(
        self,
        current: dict,
        updated: dict,
        *,
        reclaim: bool = False,
        min_remaining: int = 0,
    ) -> None:
        condition = (
            "#status = :status AND batch_sha256 = :fingerprint "
            "AND owner_token = :owner AND lease_until = :lease AND attempt = :attempt "
            "AND destination_bucket = :bucket "
            "AND destination_owner = :destination_owner"
        )
        values = {
            ":status": current["status"],
            ":fingerprint": self.fingerprint,
            ":owner": current["owner_token"],
            ":lease": current["lease_until"],
            ":attempt": current["attempt"],
            ":bucket": self.destination["destination_bucket"],
            ":destination_owner": self.destination["destination_owner"],
        }
        if reclaim and current["status"] == "IN_PROGRESS":
            values[":now"] = now_epoch()
            condition += " AND lease_until <= :now"
        elif not reclaim:
            values[":now"] = self.require_lease(current, min_remaining) + min_remaining
            condition += " AND lease_until > :now"
        try:
            self.table.put_item(
                Item=updated,
                ConditionExpression=condition,
                ExpressionAttributeNames={"#status": "status"},
                ExpressionAttributeValues=values,
            )
        except ClientError as error:
            if error_code(error) != "ConditionalCheckFailedException":
                raise
            raise IngestionError(
                "LEASE_LOST" if not reclaim else "CLAIM_RACED"
            ) from None

    def require_lease(self, item: dict, min_remaining: int = 0) -> int:
        now = now_epoch()
        if (
            item["status"] != "IN_PROGRESS"
            or item["owner_token"] != self.owner
            or item["lease_until"] <= now
        ):
            raise IngestionError("LEASE_LOST")
        if item["lease_until"] <= now + min_remaining:
            raise IngestionError("LEASE_MARGIN_INSUFFICIENT")
        return now

    def advance(
        self,
        item: dict,
        status: str = "IN_PROGRESS",
        *,
        min_remaining: int = 0,
        manifest: dict | None = None,
    ) -> dict:
        now = self.require_lease(item, min_remaining)
        updated = {**item, "status": status}
        if status == "IN_PROGRESS":
            updated["lease_until"] = now + LEASE_SECONDS
        if status == "PUBLISHED":
            if manifest is None:
                raise IngestionError("MANIFEST_REFERENCE_REQUIRED")
            for field in ("manifest_key", "manifest_version_id", "manifest_sha256"):
                updated[field] = manifest[field]
            del updated["owner_token"]
            del updated["lease_until"]
        self.replace(item, updated, min_remaining=min_remaining)
        return updated


class LandingObjects:
    def __init__(self, s3, destination: Destination, *, scoped_lookup=False):
        self.s3 = s3
        self.destination = destination.s3_args()
        self.scoped_lookup = scoped_lookup

    def verify_versioning(self) -> None:
        try:
            response = self.s3.get_bucket_versioning(**self.destination)
        except (ClientError, BotoCoreError):
            raise IngestionError("BUCKET_VERSIONING_UNVERIFIABLE") from None
        if response.get("Status") != "Enabled":
            raise IngestionError("BUCKET_VERSIONING_REQUIRED")

    def head(self, key: str, size: int, checksum: str) -> str | None:
        try:
            result = self.s3.head_object(
                **self.destination, Key=key, ChecksumMode="ENABLED"
            )
        except ClientError as error:
            if error_code(error) in {"404", "NotFound", "NoSuchKey"}:
                return None
            if self.scoped_lookup and error_code(error) in {"403", "AccessDenied"}:
                # A role with prefix-limited ListBucket can distinguish an absent
                # key without granting it an unscoped HEAD existence check.
                page = self.s3.list_objects_v2(
                    **self.destination, Prefix=key, MaxKeys=1
                )
                if all(entry["Key"] != key for entry in page.get("Contents", [])):
                    return None
            raise

        version = result.get("VersionId")
        if (
            result.get("ContentLength") != size
            or result.get("ChecksumSHA256") != checksum
            or result.get("ServerSideEncryption") != "AES256"
            or not version
            or version == "null"
        ):
            raise IngestionError("REMOTE_OBJECT_CONFLICT")
        return version

    def put_or_verify(
        self,
        key: str,
        content: bytes | bytearray | None,
        sha256: str,
        content_type: str,
        *,
        verify_only: bool,
        before_write: Callable[[], None] | None = None,
        size: int | None = None,
        content_loader: Callable[[], bytes | bytearray] | None = None,
    ) -> str:
        if content is not None:
            expected_size = len(content)
        elif size is not None and content_loader is not None:
            expected_size = size
        else:
            raise IngestionError("MISSING_OBJECT_CONTENT")
        checksum = checksum_base64(sha256)
        written_version = None
        payload = content
        for attempt in range(S3_ATTEMPTS):
            try:
                found = self.head(key, expected_size, checksum)
                if found:
                    if written_version and found != written_version:
                        raise IngestionError("REMOTE_VERSION_CONFLICT")
                    return found
                if verify_only:
                    raise IngestionError("PUBLISHED_OBJECT_MISSING")
                if written_version is None:
                    if before_write is not None:
                        before_write()
                    if payload is None:
                        payload = content_loader()
                        if len(payload) != expected_size:
                            raise IngestionError("SOURCE_SIZE_MISMATCH")
                        # Confirmar lease vigente tras leer el objeto.
                        if before_write is not None:
                            before_write()
                    result = self.s3.put_object(
                        **self.destination,
                        Key=key,
                        Body=payload,
                        ContentLength=expected_size,
                        ContentType=content_type,
                        IfNoneMatch="*",
                        ChecksumSHA256=checksum,
                        ServerSideEncryption="AES256",
                    )
                    written_version = result.get("VersionId")
                    if not written_version or written_version == "null":
                        raise IngestionError("MISSING_WRITE_VERSION")
                    found = self.head(key, expected_size, checksum)
                    if found and found != written_version:
                        raise IngestionError("REMOTE_VERSION_CONFLICT")
                    if found:
                        return found
            except ClientError as error:
                code = error_code(error)
                if code not in {
                    "409",
                    "ConditionalRequestConflict",
                    "412",
                    "PreconditionFailed",
                } and not is_retryable(error):
                    raise
            except RETRYABLE_TRANSPORT:
                # The next HEAD determines whether the previous write took effect.
                pass
            if attempt + 1 < S3_ATTEMPTS:
                time.sleep(random.uniform(0, 0.2 * 2**attempt))
        raise IngestionError("S3_RETRY_EXHAUSTED")


def manifest_bytes(
    batch: Batch, ingested_at: str, references: list[dict], *, approval_sha256=None
) -> bytes:
    september_fields = {}
    if batch.batch_id == SEPTEMBER:
        verify_september_authorization(batch.identity(), approval_sha256)
        september_fields = {
            "schema_version": SEPTEMBER_VERSION,
            "authorization_sha256": approval_sha256,
        }
    return canonical_json(
        {
            **batch.report(),
            "schema_version": "1.0.0",
            **september_fields,
            "stage": "landing",
            "status": "PUBLISHED",
            "ingested_at": ingested_at,
            "ingestion_date": (
                datetime.fromisoformat(ingested_at)
                .astimezone(TIMEZONE)
                .date()
                .isoformat()
            ),
            "files": sorted(references, key=lambda file: file["name"]),
        }
    )


def failure_status(error: Exception) -> tuple[str, str]:
    if isinstance(error, ClientError):
        if is_retryable(error):
            return "FAILED_RETRYABLE", "AWS_TRANSIENT_FAILURE"
        if error_code(error) == "BadDigest":
            return "BLOCKED", "REQUEST_CHECKSUM_REJECTED"
        return "BLOCKED", "AWS_REQUEST_REJECTED"
    if isinstance(error, RETRYABLE_TRANSPORT):
        return "FAILED_RETRYABLE", "AWS_TRANSPORT_FAILURE"
    if isinstance(error, ValueError):
        return "FAILED_RETRYABLE", "SOURCE_INTEGRITY_FAILURE"
    if isinstance(error, IngestionError):
        if error.code in {"S3_RETRY_EXHAUSTED", "LEASE_MARGIN_INSUFFICIENT"}:
            return "FAILED_RETRYABLE", error.code
        return "BLOCKED", error.code
    raise TypeError("Unsupported failure category")


def publish(
    batch: Batch,
    destination: Destination,
    s3,
    table,
    *,
    approval_sha256=None,
    scoped_lookup=False,
) -> dict:
    if batch.batch_id == SEPTEMBER:
        verify_september_authorization(batch.identity(), approval_sha256)
    objects = LandingObjects(s3, destination, scoped_lookup=scoped_lookup)
    objects.verify_versioning()
    control = BatchControl(table, batch, destination)
    item = control.claim()
    already_published = item["status"] == "PUBLISHED"

    def check_lease() -> None:
        control.require_lease(item)

    try:
        references = []
        for source in batch.files:
            if not already_published:
                item = control.advance(item)
            key = f"landing/incremental/lote={batch.number}/{source.name}"
            content_type = (
                "text/csv" if source.format == "csv" else "application/x-ndjson"
            )
            content = getattr(source, "content", None)
            loader = getattr(source, "load_content", None)
            size = len(content) if content is not None else source.size_bytes
            version = objects.put_or_verify(
                key,
                content,
                source.sha256,
                content_type,
                verify_only=already_published,
                before_write=check_lease,
                size=size,
                content_loader=loader,
            )
            references.append(
                {**source.metadata(), "s3_key": key, "version_id": version}
            )

        body = manifest_bytes(
            batch, item["ingested_at"], references, approval_sha256=approval_sha256
        )
        key = f"artifacts/manifests/incremental/lote={batch.number}/_published.json"
        sha256 = digest(body)
        if already_published and (
            item.get("manifest_key") != key or item.get("manifest_sha256") != sha256
        ):
            raise IngestionError("PUBLISHED_MANIFEST_CONFLICT")
        if not already_published:
            item = control.advance(item)
        version = objects.put_or_verify(
            key,
            body,
            sha256,
            "application/json",
            verify_only=already_published,
            before_write=check_lease,
        )

        metadata = {
            "manifest_key": key,
            "manifest_version_id": version,
            "manifest_sha256": sha256,
        }
        if already_published:
            if item.get("manifest_version_id") != version:
                raise IngestionError("PUBLISHED_MANIFEST_VERSION_CONFLICT")
        else:
            item = control.advance(item)
            control.advance(
                item,
                "PUBLISHED",
                min_remaining=FINAL_COMMIT_MARGIN_SECONDS,
                manifest=metadata,
            )
        return {
            **metadata,
            "batch_id": batch.batch_id,
            "batch_sha256": batch.sha256,
            "status": "ALREADY_PUBLISHED" if already_published else "PUBLISHED",
            "ingested_at": item["ingested_at"],
        }
    except (ClientError, *RETRYABLE_TRANSPORT, IngestionError, ValueError) as error:
        status, code = failure_status(error)
        if not already_published and code != "LEASE_LOST":
            try:
                control.advance(item, status)
            except (ClientError, *RETRYABLE_TRANSPORT, IngestionError):
                # Preserve the original failure. The lease permits later recovery.
                pass
        if isinstance(error, ValueError):
            raise
        raise IngestionError(code) from None
