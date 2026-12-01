# Project Status

Last update: 2026-12-01

## Current phase

Phase 2 - Incremental data processing and serving

## Team

| Member | Responsibility |
|---|---|
| Josue | Cloud Engineering and DevOps: Terraform, AWS, ingestion, security, orchestration, deployments and budget control |
| Juan David Guzman Perez | Data Engineering and Full Stack: Bronze maintenance, Silver, Gold, data quality, dimensional model, Neon DW SQL/publication, REST backend/Lambda code, frontend and functional tests |

Luis Vanegas left the team on 2026-12-01. His previous contributions and
authorship remain part of the project history. Revocation of his access has not
been verified and remains pending.

## Completed

- [x] Academic requirements identified.
- [x] Historical database restored in Neon.
- [x] Source database schema inspected.
- [x] Incremental file structures inspected.
- [x] GitHub repository created.
- [x] Repository cloned in WSL.
- [x] Python 3.11 configured.
- [x] uv project initialized.
- [x] Development dependencies installed.
- [x] Initial environment test passed.

## In progress

- [x] Repository documentation.
- [x] Project-specific gitignore.
- [x] Bootstrap Pull Request.

## Next tasks

- [x] Install AWS CLI.
- [x] Install Terraform.
- [x] Configure AWS authentication.
- [x] Implement initial Terraform foundation.
- [ ] Refactor Terraform into academic modules.
- [ ] Configure Landing Crawler.
- [ ] Configure AWS Budgets alerts.
- [ ] Deploy Terraform foundation.
- [ ] Implement historical ingestion.
- [ ] Implement Bronze processing.
- [ ] Build dashboard prototype.

## Academic milestones

### 2026-11-30 - Advance 1

- [x] Neon OLTP restored.
- [ ] Terraform foundation deployed.
- [ ] Historical data in Landing.
- [ ] Bronze layer processed.
- [ ] Dashboard prototype.

### 2026-12-02 - Advance 2

- [ ] Silver deduplication.
- [ ] Incremental batches 01 and 02.
- [ ] Gold dimensional model.
- [ ] At least one API endpoint.

### 2026-12-09 - Final demonstration

- [ ] Complete Step Functions pipeline.
- [ ] Public dashboard.
- [ ] Live batch 03 processing.
- [ ] Terraform destroy evidence.

## Pending decisions

- AWS deployment region selected: us-east-2.
- Existing Neon OLTP region: us-east-2.
- Verify Neon regional requirements.
- AWS Glue runtime verification.
- Incremental update semantics.
- Final dimensional model.
- Final frontend stack.
- Preliminary infrastructure budget: USD 12.31.
- Verify estimates in AWS Pricing Calculator.
- Define Terraform state management.

## Validation evidence

- Python: 3.11.18.
- Ruff lint: passed.
- Ruff format: passed.
- Pytest: 1 passed.
- AWS CLI: 2.42.5.
- Terraform: 1.17.2.
- Java: 17.
- PostgreSQL client: 18.6.
- AWS authentication: passed.
- Terraform format: passed.
- Terraform validate: passed.
- Terraform plan: 22 to add, 0 to change, 0 to destroy.
- AWS deployment region: us-east-2.
- AWS resources deployed: 0.

## Next step

Refactor the validated Terraform foundation into modules and prepare the first deployment.

## Infrastructure deployment milestone

Date: 2026-11-29

- Infrastructure Foundation deployed successfully.
- AWS region: us-east-2.
- Terraform managed resources: 25.
- S3 Lakehouse bucket accessible.
- Four Glue Data Catalog databases created.
- Landing crawler state: READY.
- DynamoDB batch control table created.
- Two Neon secret containers created.
- AWS monthly budget: USD 20.
- Terraform state stored locally with permissions 600.

Current phase: Data Ingestion.

Next tasks:
- Configure Neon OLTP connection.
- Extract historical retail tables.
- Convert Excel catalogs to CSV.
- Upload historical data to S3 Landing.
- Validate Glue crawler execution.
- Deliver Landing data to Data Engineering.

## Landing ingestion milestone — 2026-11-29

Status: COMPLETED

- Historical PostgreSQL tables: 14
- Reference catalogs: 3
- Total Landing CSV objects: 17
- Historical records: 3872362
- Catalog records: 285
- Total records: 3872647
- Total bytes: 328641036
- Storage: 313.42 MiB
- AWS region: us-east-2
- Encryption: SSE-S3 AES256
- Bucket versioning: Enabled
- Local and remote SHA-256 verification: Passed
- Landing partition: fecha_ingesta=2026-11-29
- Historical run: 20261129T231751Z-e744ca76
- Catalog run: 20261129T232758Z-b4425e58
- Upload report: landing_upload_20261129T233255309615Z.json

### Pending activities

- Extend Glue crawler to include reference catalogs.
- Execute Glue crawler.
- Validate Landing tables and record counts using Athena.
- Deliver Landing source contract to Data Engineer.
- Publish ingestion code and documentation to GitHub.

### Data Engineering considerations

- Landing CSV encoding: UTF-8.
- CSV files contain headers.
- NULL marker: \N
- DIVIPOLA department codes: strings of 2 digits.
- DIVIPOLA municipality codes: strings of 5 digits.
- Sales targets retain their original 24 monthly columns.
- Sales targets contain 151 unique store codes.
- Store BOG025 requires later referential validation.
- Incremental batch 03 remains unprocessed.


## Landing reconciliation milestone — 2026-11-29

Status: COMPLETED

- Historical records: 3872362
- Reference catalog records: 285
- Total Landing records: 3872647
- Athena actual records: 3872647
- Record count difference: 0
- Sources reconciled: 17/17
- Glue tables verified: 17
- Glue partitions verified: 17
- SerDe: OpenCSVSerde
- Landing column types: string
- NULL markers: 4304123
- Quoted NULL markers detected: 0
- Invalid CSV row widths: 0
- Multiline records: 0
- Crawler update policy: LOG
- Crawler delete policy: LOG
- Crawler state: READY
- Reconciliation bytes scanned: 328647940
- Validation report: athena_landing_validation_20261129T235333Z.json
- Metadata backup: glue_landing_backup_20261129T234820Z.json

### Data Engineering handoff

- Status: READY FOR BRONZE
- Contract: pipelines/ingestion/schemas/landing_contract.json
- Documentation: docs/ingestion/landing-handoff.md
- Contract version: 1.0.0
- GitHub publication: PENDING
- Bronze implementation verification: PENDING
- Dashboard prototype verification: PENDING

## Phase 2 team transition and status — 2026-12-01

### Team and coordination

The active team consists of Josue (Cloud Engineer and DevOps) and Juan David
Guzman Perez (Data Engineer and Full Stack Engineer). The responsibility matrix
and coordination practices are documented in
`docs/architecture/team-responsibilities.md`. Luis Vanegas left the team on
December 1, 2026; his historical contributions are retained. Access revocation
is pending verification.

### Integration and evidence status

- PR #4 (dashboard prototype) and PR #6 (Bronze pilot validation) are recorded
  as integrated into `main`.
- **Integrated code:** the repository includes the Bronze pipeline and
  dashboard prototype. Integration does not itself confirm a current AWS
  deployment or a working application-to-API connection.
- **Infrastructure deployed:** the November 29 infrastructure milestone above
  records 25 Terraform-managed resources, S3, Glue Catalog, crawler, DynamoDB,
  Neon secret containers, and the monthly budget. This is historical deployment
  evidence; current resource state has not been re-queried for this update.
- **Documented Bronze results:** `docs/BRONZE_AWS_EVIDENCE.md` and
  `docs/evidence/` report successful processing/publication and Athena count
  reconciliation of 17 sources totaling 3,872,647 rows on November 30.
- **Pending current verification:** AWS resource state, IAM metrics warning
  (`cloudwatch:PutMetricData`), and live dashboard/API integration.
- No backend/API implementation or integration is claimed as complete here.

### Second delivery priorities — 2026-12-02

- Ingest incremental batches 01 and 02.
- Process incremental data in Bronze.
- Implement Silver deduplication and data quality rules.
- Implement Gold and the dimensional model.
- Establish Neon Data Warehouse structures and publication.
- Deliver at least one functional REST endpoint.

### Final delivery — 2026-12-09

- Orchestrate the pipeline with Step Functions.
- Complete end-to-end integration.
- Deliver a public dashboard.
- Process batch 03 during the demonstration only.
- Validate and perform controlled infrastructure destruction, with evidence.

Batch 03 remains unprocessed before the final demonstration. No AWS operations
were performed as part of this documentation update.
