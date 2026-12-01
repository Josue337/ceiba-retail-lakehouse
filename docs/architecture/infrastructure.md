# Ceiba Retail Lakehouse — Infrastructure Contract

## Environment

- Project: ceiba-retail-lakehouse
- Environment: dev
- AWS region: us-east-2 (Ohio)
- Infrastructure as Code: Terraform
- AWS provider: 6.x
- AWS CLI profile: ceiba
- Academic budget limit: USD 20

## Storage

One private S3 bucket with versioning enabled,
SSE-S3 AES256 encryption and public access blocked.

| Prefix | Purpose |
|---|---|
| landing/fuente=<source>/fecha_ingesta=<date>/ | Original source data |
| bronze/fuente=<source>/lote=<batch>/ | Bronze Parquet data |
| silver/anio=<year>/mes=<month>/ | Validated data |
| gold/anio=<year>/mes=<month>/ | Analytical data |
| quarantine/ | Rejected records |
| artifacts/glue/ | Glue scripts and dependencies |
| artifacts/temp/ | Temporary ETL artifacts |
| artifacts/manifests/ | Ingestion manifests |
| athena-results/ | Athena query results |

Silver and Gold layouts are planned for subsequent milestones.

The bucket name is supplied through S3_LAKEHOUSE_BUCKET.

Landing objects must not be overwritten.

## Glue Data Catalog

- ceiba_retail_lakehouse_dev_landing
- ceiba_retail_lakehouse_dev_bronze
- ceiba_retail_lakehouse_dev_silver
- ceiba_retail_lakehouse_dev_gold

## Landing crawler

- Name: ceiba-retail-lakehouse-dev-landing-crawler
- Execution: on demand
- Targets: 17
- Historical sources: 14
- Reference catalogs: 3
- Update behavior: LOG
- Delete behavior: LOG
- Last verified state: READY

Landing schemas are explicitly configured using
the versioned Landing contract.

Do not rerun the crawler unnecessarily.

## Batch Control

DynamoDB table:

- Name: ceiba-retail-lakehouse-dev-batches
- Partition key: batch_id
- Sort key: stage
- Billing mode: PAY_PER_REQUEST

Batch control infrastructure is deployed.
Full pipeline integration remains pending.

## Security

- Glue role: ceiba-retail-lakehouse-dev-glue-role
- Private S3 storage
- Temporary AWS authentication
- Encrypted storage
- IAM permissions scoped to project resources

Team members require individually authorized access.

Do not share personal AWS credentials.

## Secrets

- ceiba-retail-lakehouse/dev/neon-oltp
- ceiba-retail-lakehouse/dev/neon-dw

Three secret entries are reported: `neon-oltp`, `neon-dw` and `neon-dw-api`.
The two DW secret values were published outside Terraform using boto3, with
one `AWSCURRENT` version each and independent passwords. Terraform manages
secret metadata only. The historical Glue policy is limited to the OLTP
secret. Future Gold and Lambda roles and effective runtime authorization
remain pending. See the [Neon DW security contract](neon-dw-security.md) and
the [structured validation evidence](../evidence/neon-dw-security-validation.json).

Secret values must never be committed to Git
or stored in Terraform configuration.

## Observability

- CloudWatch log retention: 14 days
- Glue error and output logs
- Athena execution statistics
- Ingestion manifests
- SHA-256 integrity verification

## Budget

- Monthly AWS budget: USD 20
- Actual cost notification thresholds: USD 10 and USD 20
- Promotional credits excluded from budget calculation

AWS Budgets provides notifications, not a hard spending cap.

Monitor accumulated project costs throughout the delivery.

## Terraform State

Local state during initial development.

Only the designated infrastructure owner
may execute Terraform apply or destroy.

State files, execution plans and private variables
must remain outside Git.

Remote state migration is pending.

## Deployment Status

### Neon DW security — operator-reported checkpoint 168.7.2

- Terraform Apply: 1 added, 1 changed, 0 destroyed; 27 resources managed.
- Neon DW is in Ohio; PostgreSQL 18.7. The separate ETL and API database
  roles and their reported permission checks are detailed in the security
  contract.
- An independent WSL audit reported both secret-based connections passed,
  using client TLS with `verify-full` and `channel_binding=require`. Its
  `pg_stat_ssl` observation was `(False, None)` for both roles; it does not
  verify Neon internal transport encryption.
- IAM simulation reported 6 evaluations (2 allowed, 4 implicit denies, no
  explicit denies or failures). Simulation does not establish real IAM
  authorization.
- Glue Gold and Lambda runtime TLS and authorization checks, their specific
  IAM roles, dimensional DDL/migrations, API grants review, and Neon storage
  capacity check remain pending. Batch 03 is reserved for the final defense.

See the [Neon DW security contract](neon-dw-security.md) and
[validation evidence](../evidence/neon-dw-security-validation.json).

As of 2026-11-29:

- Foundation resources deployed: 25
- AWS region: us-east-2
- Glue databases: 4
- Landing crawler targets: 17
- Landing CSV objects: 17
- Landing records: 3872647
- Athena reconciled records: 3872647
- Record count difference: 0
- Landing tables verified: 17
- Landing partitions verified: 17
- Crawler schema protection: Applied

Landing infrastructure and ingestion are operational.

Bronze implementation and dashboard verification
remain pending confirmation.

## Data Engineering Contract

- Contract: pipelines/ingestion/schemas/landing_contract.json
- Handoff: docs/ingestion/landing-handoff.md
- Contract version: 1.0.0
- Business timezone: America/Bogota

## Operational Rules

- Preserve original Landing objects.
- Use explicit schemas.
- Preserve identifiers and geographical codes.
- Preserve NULL semantics.
- Never process lote_03 before the final demonstration.
- Review costs before executing paid services.
- Obtain approval before apply or destroy.
- Do not duplicate infrastructure.
- Do not publish credentials or source datasets.

## Known Limitations

- Terraform remote state migration remains pending.
- Functional ingestion tests remain pending.
- Athena reconciliation verifies record counts,
  not complete field-level integrity.
- Athena NULL interpretation remains unverified.
- Bronze NULL handling requires validation.
- Crawler LOG policies do not guarantee absolute
  protection of all partition metadata.
- Actual AWS billing requires independent verification.

## Subsequent Milestones

- Silver transformations
- Gold dimensional model
- Neon Data Warehouse
- Definitive REST API
- Step Functions orchestration
- Final incremental batch demonstration
- Controlled infrastructure teardown
