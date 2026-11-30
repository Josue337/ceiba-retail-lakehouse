# Ceiba Retail Lakehouse — Landing Handoff

## 1. Delivery information

- Milestone: Avance 1
- Date: 2026-11-29
- Responsible role: Cloud Engineer / DevOps
- Receiving role: Data Engineer
- Status: READY FOR BRONZE

## 2. AWS infrastructure

- Region: us-east-2
- Environment: dev
- AWS profile: ceiba
- Landing database: ceiba_retail_lakehouse_dev_landing
- Bronze database: ceiba_retail_lakehouse_dev_bronze
- Glue role: ceiba-retail-lakehouse-dev-glue-role
- Batch control table: ceiba-retail-lakehouse-dev-batches

The S3 bucket name is provided through S3_LAKEHOUSE_BUCKET.

Do not create duplicate infrastructure or share credentials.

## 3. Landing data

- Historical PostgreSQL tables: 14
- Historical records: 3872362
- Reference catalogs: 3
- Reference catalog records: 285
- Total sources: 17
- Total records: 3872647
- Total bytes: 328641036
- Partition date: 2026-11-29
- S3 encryption: SSE-S3 AES256
- S3 versioning: Enabled

Landing path:

landing/fuente=<source>/fecha_ingesta=2026-11-29/<source>.csv

## 4. Source contract

Contract file:

pipelines/ingestion/schemas/landing_contract.json

Contract version: 1.0.0

The contract defines:

- Source names
- Column names and order
- Landing data types
- Expected record counts
- Relative S3 paths
- Source origin
- Batch identifiers

## 5. CSV reading configuration

- Encoding: UTF-8
- Header: true
- Separator: comma
- Quote character: double quote
- Escape character: double quote
- NULL marker: \N
- Multiline: false for the audited initial snapshot
- Infer schema: false
- Initial source column types: string

Recommended PySpark reader options:

    .option("header", "true")
    .option("encoding", "UTF-8")
    .option("sep", ",")
    .option("quote", '"')
    .option("escape", '"')
    .option("nullValue", r"\N")
    .option("multiLine", "false")
    .option("inferSchema", "false")
    .option("mode", "FAILFAST")

Use the explicit column schema from the Landing contract.

## 6. Data quality evidence

- Local CSV structure validation: PASSED
- Local and remote SHA-256 verification: PASSED
- Invalid row widths: 0
- Multiline records: 0
- Records with embedded commas: 2
- NULL markers: 4304123
- Quoted NULL marker occurrences detected: 0
- Athena source reconciliation: 17/17
- Expected records: 3872647
- Actual records: 3872647
- Record count difference: 0

Athena reconciliation query:

a3629114-6847-4d35-bc5e-e21cb7b521a8

Validation report:

athena_landing_validation_20261129T235333Z.json

## 7. Bronze implementation requirements

Read the initial Landing snapshot and write Parquet.

Expected Bronze partition structure:

bronze/fuente=<source>/lote=<batch_id>/

Use batch identifiers from the Landing contract.

Include the technical metadata columns:

- _origen
- _fuente
- _lote
- _fecha_ingesta
- _hash_registro

Preserve all source records during Bronze ingestion.

Validate record counts independently for every source.

Do not deduplicate records during Bronze ingestion.

Do not overwrite Landing files.

Do not convert monetary amounts to floating-point types.

Preserve geographical codes and identifiers.

## 8. Important data considerations

- DIVIPOLA department codes contain 2 digits.
- DIVIPOLA municipality codes contain 5 digits.
- Sales targets contain 151 unique store codes.
- Store BOG025 requires later referential validation.
- Sales targets retain their 24 monthly columns.
- NULL values must not be replaced indiscriminately.
- Business timezone: America/Bogota.

## 9. Scope restrictions

The first milestone focuses on Landing and Bronze.

Silver, Gold and definitive orchestration are deferred.

Incremental batch 03 must remain unprocessed
until the final academic demonstration.

Do not execute additional paid AWS jobs without approval.

## 10. Known limitations

- Athena reconciliation validates record counts,
  not complete field-level semantic integrity.
- PySpark NULL handling must be verified in Bronze.
- Athena NULL marker interpretation remains unverified.
- Glue crawler update and delete policies are LOG.
- Do not rerun the Landing crawler unnecessarily.
- Functional automated ingestion tests remain pending.
- The current contract describes the initial snapshot.
- AWS access for other team members requires
  separately authorized permissions.
