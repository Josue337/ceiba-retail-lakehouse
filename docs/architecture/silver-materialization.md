# Silver - Versioned Bronze materialization

## Status

Local implementation validated with simulated AWS clients.
Not approved for AWS deployment.

Validation:
- Bronze reader: 32 tests passed.
- Materialization: 29 tests passed.
- Combined validation: 61 tests passed.
- Ruff: passed.
- Formatting: 83 files compliant.

## 1. Exact source versions

DynamoDB ETL is the publication authority.

Silver requires a consistent read of the Bronze control
record with status PUBLISHED.

The Bronze manifest is retrieved using its exact VersionId
and validated against the registered SHA-256 digest.

Parquet files are copied using S3 CopyObject with:
- Explicit source VersionId.
- CopySourceIfMatch using the registered ETag.
- Expected source and destination bucket owner.
- SSE-S3 encryption (AES256).

The destination VersionId is recorded.

Parquet contents are not downloaded into driver memory.

Objects larger than 5,000,000,000 bytes are rejected.
Multipart copy is not currently implemented.

## 2. Temporary storage

The existing Lakehouse bucket is reused.

Temporary prefix:

silver/_staging/execution_id=<uuid>/lote=<number>/

Each table has a separate fuente=<table>/ directory.

Only batches lote_01 and lote_02 are authorized.

## 3. Execution isolation

Each attempt uses an independent UUID.

Destination filenames are deterministic within an attempt.

Existing nonempty staging prefixes are rejected.

Retries after partial failure use a new execution identity.

A prefix existence check is not an atomic lock.
Concurrent writers using the same execution identity
remain a deployment blocker.

## 4. Minimum IAM permissions

Proposed permissions:

- dynamodb:GetItem on the Bronze ETL control table.
- s3:GetBucketVersioning on the Lakehouse bucket.
- s3:ListBucket restricted to required prefixes.
- s3:GetObjectVersion on authorized Bronze objects.
- s3:GetObject for required current-version verification.
- s3:PutObject restricted to Silver staging.
- s3:GetObject and s3:GetObjectVersion on Silver staging.

Silver must not modify Bronze objects or control records.

Spark requires read access to the staged objects.

Final IAM and bucket policies require Cloud Engineer review.

Separate control tables for Bronze, Silver and Gold
are proposed to enforce stage-level write isolation.

This proposal is pending infrastructure approval.

## 5. Integrity and stability

The implementation verifies:

- Bronze publication identity.
- Manifest SHA-256.
- Source object versions.
- Destination object versions.
- Object sizes and ETags.
- AES256 encryption.
- Complete destination inventory.

ETags are not equivalent to SHA-256 content digests.

The staging inventory must remain stable throughout
all Spark actions, including lazy evaluations.

Pre-read and post-read checks are necessary but do not
guarantee immutability during processing.

Deployment requires an enforceable write-once strategy
or equivalent version-pinned reading mechanism.

A separate read-only Spark role alone is insufficient
if another principal can overwrite the staged objects.

Conditional multipart completion is a candidate
write-once alternative to ordinary CopyObject.

Physical Spark schema and row-count validation
remain pending.

## 6. Expiration and failure recovery

Proposed lifecycle retention: one day.

The final lifecycle configuration must handle:
- Current object expiration.
- Noncurrent object version expiration.
- Expired delete markers.
- Incomplete multipart uploads, if introduced.

Lifecycle execution is asynchronous.

Retention must exceed the maximum processing and
recovery window.

Failed attempts must never be published.

Partial copies remain isolated until expiration.
Retries use a new execution identity.

DynamoDB conditional execution claims and recovery
leases remain pending for Silver.

## 7. Estimated resource impact

Let N be the number of source Parquet objects.
Let B be their combined size in bytes.

Temporary storage per attempt: B bytes.

The current materialization implementation performs:
- N CopyObject requests.
- 4N HeadObject requests.
- One initial ListObjectsV2 request.
- Additional paginated inventory listing requests.

These figures exclude Bronze publication verification,
SDK retries and subsequent Spark reads.

Storage cost estimate:

(B / 1,000,000,000) * retention_days / 30
* regional_storage_price_per_GB_month

Request cost estimate:

(N / 1000) * copy_request_price_per_1000
+ (4N / 1000) * head_request_price_per_1000
+ (list_requests / 1000) * list_request_price_per_1000

Repeated failed attempts increase temporary storage.

Copies currently execute sequentially.
Processing time depends on object count, object size,
S3 request latency and Spark validation overhead.

Actual measurements require published inventories
and an authorized AWS execution.

No AWS cost or performance measurements are claimed.

## 8. Tests

Local tests cover:

- Exact source version selection.
- Manifest identity preservation.
- No Parquet download into driver memory.
- Independent execution prefixes.
- Existing staging prefix rejection.
- Invalid execution identities.
- Unpublished Bronze rejection.
- Unsupported object sizes.
- Incorrect source and destination versions.
- Missing destination ETag.
- Incorrect encryption and object metadata.
- Changed current object versions.
- Missing and unexpected inventory objects.
- Partial copy failure and retry isolation.
- No Bronze control modifications.
- Reserved batch rejection.

Pending validation:

- Real Spark Parquet schema compatibility.
- Physical row counts.
- Concurrent execution claims.
- Enforced staging immutability.
- AWS IAM and bucket policy integration.
- Lifecycle expiration.
- Real AWS request and duration measurements.

## Deployment restrictions

No AWS deployment is authorized.

No remote database migration is authorized.

Batch lote_03 remains reserved for the final demonstration.
