# Silver and Gold Glue Runtime Contract

Status: deployment disabled. The [Silver release handoff](silver-release-handoff.md) supersedes the Silver argument, approval and IAM sections below.

## Runtime

- AWS Region: us-east-2.
- AWS Glue: 5.0.
- Python: 3.11.
- Initial workers: 2 G.1X.
- Initial timeout: 15 minutes.
- Maximum concurrent runs: 1 per job.
- Automatic retries: 0.
- Job bookmarks: disabled.
- Spark session timezone: UTC.
- Spark ANSI mode: enabled.

Worker sizing and timeout require full-volume validation.

## Entrypoints

- Silver: pipelines/silver/glue_job.py.
- Gold: pipelines/gold/glue_job.py (pending).

## Common arguments

| Argument | Contract |
|---|---|
| --JOB_NAME | Glue job name |
| --bucket | Lakehouse bucket |
| --bucket_owner | AWS account ID, 12 digits |
| --execution_id | UUID, 32 lowercase hexadecimal characters |
| --etl_control_table | DynamoDB ETL control table |
| --input_manifest_key | Authorized input manifest |
| --input_manifest_version_id | Exact S3 object version |
| --input_manifest_sha256 | SHA-256, 64 hexadecimal characters |
| --artifact_revision | Full Git commit, 40 hexadecimal characters |

Gold-specific proposed arguments:

- --hmac_secret_id
- --hmac_secret_version_id
- --timestamp_basis

## S3 prefixes

Silver input:

- manifests/silver-input/
- manifests/authorizations/
- bronze/

Silver temporary materialization:

- silver/_staging/

Proposed output:

- silver/runs/execution_id=<uuid>/
- gold/runs/execution_id=<uuid>/

Proposed artifacts:

- artifacts/silver/<revision>/
- artifacts/gold/<revision>/

## Silver input contract

The consolidated input manifest must reference exactly:

- Historical Bronze.
- Incremental lote_01.
- Incremental lote_02.
- Explicit quarantine authorization.

All references require an object key, version ID and SHA-256.

Incremental Bronze references must match their PUBLISHED
DynamoDB control records before materialization.

The historical inventory schema is implemented. The authorized inventory and its exact version remain pending.

## IAM requirements

Silver requires scoped read access to authorized Bronze
objects, manifests and authorization documents.

Gold requires scoped read access to approved Silver
publications and the explicitly authorized HMAC secret.

Both jobs require scoped access to their own artifacts,
temporary locations, output prefixes and CloudWatch Logs.

S3 actions to evaluate:

- s3:GetBucketLocation
- s3:GetBucketVersioning
- s3:ListBucket
- s3:GetObject
- s3:GetObjectVersion
- s3:PutObject
- s3:AbortMultipartUpload
- s3:ListMultipartUploadParts
- s3:ListBucketMultipartUploads

DeleteObject must be restricted to approved temporary
locations and any necessary uncommitted task output.

Published data must be protected against modification
and deletion.

DynamoDB actions to evaluate:

- dynamodb:GetItem
- dynamodb:PutItem

Silver must not modify Bronze control records.
Gold must not modify Silver control records.

Exact stage-level write authorization remains pending.
The existing table key schema must be preserved.

## Secrets

Silver: no Secrets Manager access required.

Gold transformation:

- ceiba-retail-lakehouse/dev/customer-hmac
- Explicit secret VersionId.
- Canonical Base64-encoded 32-byte HMAC key.

Neon publication is a separate authorization boundary.
Gold transformation does not require Neon credentials.

## Publication and idempotency

Proposed publication model:

1. Verify input identity.
2. Acquire an exclusive ETL execution lease.
3. Write to an isolated attempt prefix.
4. Validate output schema, counts and object inventory.
5. Write a versioned publication manifest.
6. Commit the authoritative DynamoDB publication record.

Only committed publications may be consumed downstream.

Retries must not overwrite previously published data.
The final control identity and fencing implementation
remain pending.

## Deployment restrictions

- Do not enable Silver or Gold jobs yet.
- Do not execute remote SQL migrations.
- Do not publish to Neon.
- Do not provision additional paid resources.
- Do not process lote_03.

## Open blockers

- Exact historical Bronze object inventory.
- Official authorization of four conflicting families.
- Full-volume quality and reconciliation.
- Silver and Gold publication implementation.
- Reproducible artifact packaging.
- Effective IAM validation.
- Neon storage capacity.
- SQL API security migration.
