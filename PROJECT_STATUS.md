# Project Status

Last update: 2026-12-08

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

- [x] Silver deduplication and committed publication in AWS.
- [x] Incremental batches 01 and 02 through Silver.
- [x] Gold dimensional model published and reconciled in Neon DW.
- [x] `GET /dev/sales/summary` served with AWS_IAM and reconciled with SQL.

### 2026-12-09 - Final demonstration

- [ ] Complete Step Functions pipeline.
- [ ] Public dashboard.
- [ ] Live batch 03 processing.
- [ ] Terraform destroy evidence.

## D22 — Silver completed in AWS

- Integrated revision: `5243896d00426590eb0222569b1e13cd6102d944`.
- Silver status: `SUCCEEDED` in 1,223 seconds, consuming 4,892 DPU-seconds.
- Published and verified: 4,338,243 records, 17 tables, 72 files, generation 1 and fencing token 2.
- Execution: `98d00fd8105c461c92fe94d9b12c1c1b`.
- [Committed Silver manifest and Gold release hashes](docs/evidence/d22-release.json).
- Gold artifacts and Lambda ZIP built locally. The Neon DW was empty, Gold had no current or earlier publication, and API Gateway served only health when checked.
- [Gold and sales summary activation procedure](docs/architecture/d22-gold-activation.md).

## D23.1 — Gold Parquet and Athena

- Local implementation for versioned Gold Parquet, differential DW publication,
  generation 1 backfill and explicit cataloging of 17 Silver and 12 Gold tables.
- Local verification passed 40 directed tests with Spark and PostgreSQL and
  13 Silver/Gold Terraform cases with simulated AWS.
- Remote activation is pending review, authorization and budget confirmation.
- [Storage contract, recovery and activation procedure](docs/architecture/d23-gold-s3-athena.md).

## D23.4.2 — API REST completa en AWS

- Terraform aplicó el plan autorizado de 12 altas, 3 cambios y 1 baja.
  El stage `dev` de la API `y7s7070fsb` apunta al deployment `uad4wj`.
- Health responde 200 sin firma. Las nueve rutas analíticas responden 403
  sin firma y 200 con SigV4. Los filtros, la conciliación SQL y el inventario
  Gold de 12 tablas pasaron. Productos tardó 8,401 s y devolvió 831.490 bytes
  en la validación oficial.
- El proveedor y el rol IAM de Vercel Production están creados. La confianza
  y los permisos se cotejaron en IAM. La prueba con el token real queda
  pendiente de coordinación con Juan.
- Silver y Gold permanecen en generación 1 con sus referencias originales.
  Se confirmaron el recibo PostgreSQL, los 78 Parquet, las 29 tablas Athena
  y los sellos S3. El lote 03 sigue reservado para la demostración.

[Evidencia sanitizada](docs/evidence/d23-4-2-api-activation.json) ·
[Activación y recuperación](docs/architecture/d23-4-1-vercel-oidc.md).

## D23.4.3 — Optimización local de Productos y Pagos

- Migración 015 aplicada al benchmark local `ceiba-dw-perf` en PostgreSQL
  17.12, con 2 CPU, 2 GiB y red deshabilitada. Se respaldaron las funciones
  previas y se detuvo la instancia PostgreSQL 18 auxiliar.
- Regresiones comercial, financiera y de permisos aprobadas, incluidos
  ocho escenarios de equivalencia JSONB. El refresco del dashboard pasó
  su prueba de concurrencia.
- La aceptación de rendimiento sigue abierta. En tres rondas de 015,
  Productos registró medianas de 11,702 s individual y 11,733 s
  concurrente, por encima de los umbrales de 5 s y 8 s. Pagos registró
  medianas de 4,912 s y 4,888 s.
- El prototipo original diario por tienda pasó rendimiento y regresiones,
  pero ocupa 522,539 MiB en la auditoría y su integración no está
  autorizada. Josué fijó 100 MiB adicionales por candidato.
- La repetición independiente de 015 confirmó que Productos supera
  ambos umbrales. El frontend limita la concurrencia y carga Productos
  bajo demanda. Chromium pasó las pruebas con respuestas simuladas y
  con PostgreSQL real.
- El candidato mensual exacto ocupa 4,539 MiB y completó Productos y
  Pagos en un máximo de 3,382 s para el rango de meses completos probado.
  Las variantes diarias rebasaron 100 MiB.
- La migración independiente 016 y su interfaz SQL están preparadas para
  revisión. En la prueba sintética, ambas generaciones reconciliaron con
  los hechos, los lectores conservaron instantáneas coherentes y la
  reversión restauró los hashes de 015. En HTTP local, la pareja sin
  filtros con 016 tardó como máximo 4,714 s. D23.4.3 sigue abierta hasta
  validar con Josué la integración Gold y la latencia HTTP oficial.

[Reproducción y propuesta para Josué](docs/architecture/d23-4-3-query-optimization.md).

## D23.5.1 — Compatibilidad local del lote 03

El contrato regional versionado incorpora siete fuentes en Landing y Bronze.
Silver admite una entrada aprobada con histórico y lotes 01 a 03 y conserva
17 tablas. Gold conserva el modelo dimensional de 12 tablas e interpreta
los timestamps de septiembre desde UTC.

La habilitación de septiembre queda pendiente de la sustentación y de la
confirmación del perfil regional y la semántica de `VR_BRUTO`. La revisión
local presenta los contratos y los permisos e interfaces para la intervención
posterior de IAM y Step Functions. [Contrato y procedimiento](docs/architecture/d23-5-1-september-batch.md).

## D23.5.1.1 — Integración transaccional local de Gold y 016

Gold refresca los agregados mensuales en la transacción que registra el
recibo y CURRENT de PostgreSQL cuando se habilita la versión `016`.
El laboratorio sintético validó claves sustitutas, conciliación Decimal,
rollback conjunto, fencing y recuperación tras un COMMIT de resultado
desconocido. Los dos casos de aprobación Gold corregidos pasaron.

La mediana local pasó de 0,737 s con 015 a 0,787 s con la integración y
90.112 bytes de almacenamiento auxiliar en la muestra de 12.000 facturas.
Quedan pendientes la capacidad oficial, la autorización de activación y
la latencia HTTP de D23.4.3. El lote 03 original sigue reservado.
[Contrato, resultados y secuencia futura](docs/architecture/d23-5-1-1-gold-monthly.md).

El diagnóstico final del 8 de diciembre corrigió los fixtures locales de
Terraform y una aserción de argumentos Bronze de D23.5.1. Pasaron los
92 casos afectados y 15 planes Terraform con AWS simulado.
[Clasificación y evidencia](docs/architecture/d23-5-1-1-gold-monthly.md#diagnóstico-final-del-8-de-diciembre).

## D23.5.2 — Orquestación local de septiembre

La máquina Standard, las dos Lambdas y los permisos incrementales están
implementados localmente y deshabilitados por defecto. El flujo requiere
aprobaciones independientes, verifica las publicaciones y espera el recibo
Gold y el catálogo sellado. Pasaron 244 pruebas dirigidas y 17 planes
Terraform simulados. El lote 03 original sigue reservado y no se ha
procesado. Quedan pendientes la aprobación de la configuración operativa,
la publicación de artefactos y D23.5.3.
[Contrato y runbook de sustentación](docs/architecture/d23-5-2-september-workflow.md).

## D23.5.3.A/B.1 — Preparación del relevo de septiembre

Silver admite preproteger otra revisión y retener la anterior tras el
cambio. Las dos Lambdas de septiembre usan concurrencia compartida y el
ZIP lleva el SDK fijado. El plan real de preprotección propone ocho
ampliaciones de políticas, sin altas, reemplazos ni bajas. La política S3
equivalente ocupa 22.528 bytes con los sellos G1 y bloquea el despliegue
completo al superar 20 KiB. La ampliación de guardas a
prefijos de release reservados sigue pendiente de revisión.
[Secuencia y controles](docs/architecture/d23-5-2-september-workflow.md#preparación-d2353ab1).

## D23.5.3.A/B.2 — Protección por prefijo de release

Se verificaron por metadatos S3 siete prefijos exclusivos de artefactos
Silver y Gold. El candidato amplía solo a esos prefijos las denegaciones
del publicador, escritura condicional y borrado de versiones. Conserva
los sellos G1 y deja la política en 15.094 bytes, o 15.327 con dos sellos
G2 sintéticos. El plan real de preprotección propone ocho actualizaciones
sin reemplazos ni bajas. Quedan pendientes la autorización de apply, la
publicación de código y cuarentena y los dos ARN independientes.
[Alcance y procedimiento](docs/architecture/d23-5-2-september-workflow.md#protección-por-prefijo-d2353ab2).

## D23.5.3.B.5 — Activación IAM

Se aplicó el plan IAM autorizado con tres altas y cuatro cambios en sitio,
sin bajas ni reemplazos. Silver y Gold Approver confían en el rol de entrada
de aprobación y reciben lectura versionada de sus manifiestos G1. Se
cotejaron las cuatro confianzas y las tres políticas efectivas. Los dos
punteros `CURRENT` siguen en G1 con la misma llave, versión y SHA-256. El
flujo de septiembre y el flag mensual siguen deshabilitados. La aprobación
operativa se separa por sesión AWS Login. Ambos integrantes conservan acceso
al rol administrativo base, por lo que la separación no constituye
aislamiento administrativo absoluto. La cuarentena vacía queda pendiente
del visto bueno verificable de Juan y de autorización de publicación.

## D23.5.3.D.1 — Plan oficial del workflow

El plan completo propone 23 altas, 12 cambios en sitio, 0 bajas y
0 reemplazos. Configura Step Functions Standard de inicio manual y fija
la cuarentena oficial por llave, VersionId y SHA-256. Se cotejaron las
tres fuentes previas, los nueve artefactos Glue y los dos punteros G1.
La política S3 conserva las denegaciones y los dos sellos Athena en
15.094 bytes. La Lambda de control solo recibe los campos de Bronze
que consume y Terraform verifica el límite de 4 KiB. Pasaron cinco
pruebas Terraform dirigidas y el ZIP se reprodujo byte a byte.

El plan y la verificación posterior se guardaron fuera del repositorio.
El despliegue requiere autorización explícita. Los agregados mensuales
siguen deshabilitados hasta inicializar y conciliar G1 y confirmar la
capacidad de Neon.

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

## Initial foundation validation evidence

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

## D22 — Second academic advance completed

D22 verified the Bronze invoice timestamp basis as `utc` for historical data
and batches 01 and 02. The Neon Free per-project storage limit of 1 GB covers
the estimated 732 MB including the current usage and optimized load peak.
AWS Budgets reported USD 0.013 against the USD 20 limit.

The D22 implementation was committed locally as `a103964`. The Gold
protection Apply completed with 6 IAM additions, 1 bucket-policy update
and 0 deletions. The publisher, approver and invoker profiles each assumed
the corresponding role in STS. The DW schema migration committed in one
transaction on Neon PostgreSQL 18.7. The subsequent financial-policy
transaction verified that E is the only status included in sales indicators.
A remains available for traceability in the warehouse model.

The definitive Gold Apply completed with 5 additions, 0 changes and
0 deletions. The single authorized Glue run succeeded in 340 seconds and
used 1,362 DPU-seconds (estimated USD 0.1665 in Glue compute). The
versioned S3 receipt, PostgreSQL receipt and DynamoDB CURRENT/RUN matched
at generation 1. Neon row counts matched the receipt across 12 tables
with 4,274,472 rows. Independent SQL confirmed all four sales-summary
metrics for July–August, including only E; A remains present in the fact
table. PostgreSQL measured 668,590,080 bytes for the database after load.

The API Apply completed with 2 additions, 3 changes and 1 deletion for
the previous API Gateway deployment. It updated Lambda and kept API ID
`y7s7070fsb` and stage `dev`. `GET /dev/health` returned HTTP 200 with
`status: ok`. `GET /dev/sales/summary` returned HTTP 403 unsigned and HTTP 200
with SigV4. The four indicators matched independent SQL for July–August 2026.
The immediate analytical check returned HTTP 404. Read-only verification
confirmed the active deployment and the IAM method, and the repeated check
passed after that verification.

Batch 03 and Step Functions remain scheduled for the final demonstration.
[D22 procedure](docs/architecture/d22-gold-activation.md) ·
[Consolidated evidence](docs/evidence/d22-gold-activation.json)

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

## Incremental Landing publication — 2026-12-01

Status: PUBLISHED — operator-reported results; this documentation update did
not query AWS.

- Region: us-east-2.
- Contract and schema versions: 1.0.0.
- Contract SHA-256: `134d160bf50cbfaae6d4fae69e54447a1dd07f5af2df12e47c621bd666362fcf`.
- Both Landing control items were reported as `PUBLISHED`, attempt 1.
- The operator reported reconciliation passed and a sequential second run
  returned `ALREADY_PUBLISHED`, with files, manifest and control unchanged.
- This is sequential idempotency evidence. It does not prove absolute
  exclusion under concurrent execution.

| Batch | Source period | Landing records | Bytes | Ingested at (UTC) | Batch SHA-256 | Manifest key | Manifest version | Manifest SHA-256 |
|---|---|---:|---:|---|---|---|---|---|
| lote_01 | 2026-07 | 236279 | 19285088 | 2026-12-01T20:52:25+00:00 | `070497de4791b4824ba5e6c122f6e1903811ec80ec5aed95c5baf9644a2e58fd` | `artifacts/manifests/incremental/lote=01/_published.json` | `URnU0ZUDQQeswB4afCR2eR8.y7CEK1R9` | `4795f260d0e82c1bfeaab1fe4c222760f7ba54befc258c3a211574a08c2ca737` |
| lote_02 | 2026-08 | 42832 root records | 45069838 | 2026-12-01T21:00:07+00:00 | `4cc98343b92e3f13dec597e37e94343aca6e1067bb841b6ac9150ee39a16b4fc` | `artifacts/manifests/incremental/lote=02/_published.json` | `MVNqcTFq.Kl.zQfEdzRV5BNWPzD7uS75` | `d44f62ab8d04fe895ff3e1bab654599e0850bba3b90424a5dce2af63772b1eec` |

The operator-reported consolidated Landing total is 6 original files,
279111 root records and 64354926 bytes. Lote 02 has 2622 customer records,
40210 invoice records, 150755 nested detail records and 41725 nested payment
records. Its expected Bronze-normalized count is 235312. The consolidated
expected Bronze incremental count before deduplication is 471591.

The evidence reconciles local results and manifest checksums. Remote records
were not physically recounted. The validation details and provenance are in
`docs/evidence/incremental-landing-validation.json`.

This milestone closes Landing publication only. Incremental Bronze execution
and reconciliation, Silver, Gold, Neon DW and endpoint integration remain
pending verification.

### Handoff and prerequisites for point 167

- Give Juan the exact manifest key, version and SHA-256 for each lot, plus
  batch ID and control-table name.
- Glue must confirm the `(batch_id, stage=landing)` item is `PUBLISHED` and
  that its manifest key, version and SHA-256 match before consuming data.
- Read manifest and source objects by their recorded S3 versions.
- The dedicated incremental Bronze policy scoped to the eight S3 keys and the
  two DynamoDB batch keys is prepared in Terraform. The role must be deployed
  before the consumer can use those permissions.
- Landing publication and sequential idempotency were reported. Glue
  incremental Bronze processing is a separate milestone and has not been
  declared complete.

## Phase 2 Glue infrastructure — checkpoint 167.8.2

Terraform configuration is prepared on `feat/phase2-glue-infrastructure`
against base commit `9ff2715`. Bronze incremental, Silver and Gold are
disabled and undeployed. The dedicated Bronze incremental IAM role is
defined in Terraform and remains undeployed.

- The independent audit's seven findings were corrected. The reported local
  checks passed for 40 synthetic configuration cases and 11 S3 prefix cases.
  Nine protected arguments were verified. The Terraform graph preserved 11
  historical dependencies. Terraform formatting, `terraform validate` and
  `git diff --check` passed.
- The operator reported a real AWS Plan with 0 to add, 0 to change and 0 to
  destroy. Its only change was the new `phase2_glue_jobs` output with an empty
  map. The subsequent Apply succeeded with 0 added, 0 changed and 0 destroyed.
  The 26 existing Terraform-managed resources were retained.
- There were no new Glue job runs. Batch 03 remained unprocessed. This
  documentation update records the reported results without re-querying AWS.

Bronze incremental activation awaits Juan's Glue 5.0 script, ZIP and runtime
contract, verification of both artifact versions and SHA-256 hashes, approved
output prefixes and an authorized invoker that validates the batch arguments.
Silver and Gold remain blocked pending their reviewed data and argument
contracts, verified artifacts and reviews of their external execution roles.

See the [activation requirements](docs/architecture/phase2-glue-infrastructure.md)
and [structured validation evidence](docs/evidence/phase2-glue-infrastructure-validation.json).

## Neon DW security — checkpoint 168.7.2

The following outcomes are operator-reported; this documentation update did
not contact Neon or AWS. Terraform Apply was reported as 1 added, 1 changed,
0 destroyed, with 27 managed resources. Three Secrets Manager entries are
reported: `neon-oltp`, `neon-dw` and `neon-dw-api`. The historical Glue policy
is limited to the OLTP secret. The two DW secret values were published with
boto3 outside Terraform, each has one `AWSCURRENT` version, and their
passwords are independent.

- Neon project: `ceiba-retail-dw`, branch `production`, database `ceiba_dw`,
  schema `dw`, region Ohio. Reported versions: PostgreSQL 18.7, psycopg 3.3.9
  and libpq 18.6.
- `ceiba_etl` and `ceiba_api` are independent non-administrative roles and
  lack `CREATE` on `dw`. ETL `INSERT`, `SELECT`, `UPDATE` and `DELETE` passed.
  API `SELECT` passed; `INSERT`, `UPDATE`, `DELETE` and `TRUNCATE` were denied.
- The administrative password was rotated and the new connection validated.
  A WSL audit retrieved only the AWS secrets and reported both connections,
  identities, database, `USAGE`, denied `CREATE`, client TLS, `verify-full`
  and `channel_binding=require` as passed. The local CA used was
  `/etc/ssl/certs/ca-certificates.crt`; it is not part of the secret contract.
  `pg_stat_ssl` returned `(False, None)` for both roles. This is a diagnostic
  observation consistent with TLS termination at the proxy; internal Neon
  transport encryption was not verified.
- The boto3 IAM simulation reported 6 evaluations: 2 `allowed`, 4
  `implicitDeny`, 0 `explicitDeny`, 0 failures; the exact ARN was validated
  for each evaluation. Simulation is not a real authorization test.
- The secret JSON contract is `host`, `port`, `dbname`, `username`,
  `password`, `sslmode`, `channel_binding`. The integration contract was sent
  to Juan; technical response is pending.
- Operator-reported checks: `git diff --check`, `terraform fmt -check
  -recursive` and `terraform validate` passed. They are recorded as reported,
  not re-run in this documentation task.

Pending work: test TLS and effective authorization from Glue Gold and Lambda;
define specific IAM roles for future consumers; complete dimensional DDL and
migrations; restrict `ceiba_api` to approved analytical views or tables before
API exposure and review default privileges; confirm Neon storage capacity
before dimensional loading; and reserve batch 03 for the final defense.

Structured, redacted evidence and its limitations are recorded in
[`docs/evidence/neon-dw-security-validation.json`](docs/evidence/neon-dw-security-validation.json).
See the [Neon DW security contract](docs/architecture/neon-dw-security.md).

## Bronze incremental ETL infrastructure — checkpoint 168-B.3

Branch `feat/bronze-etl-infrastructure` starts at `ac72bac`, which integrated
the Bronze control separation from PR #13 (`7938a83`). Terraform now defines
the independent ETL table and its name and ARN outputs. The incremental
Bronze role uses versioned reads on the exact Landing keys and read-only
access to Landing control. It uses `GetItem` and `PutItem` on ETL control for
lots 01 and 02 and writes to the four approved Bronze table paths, run
manifests, and dedicated temporary storage. The three stage jobs remain
disabled by default. The changes are local and await independent review.

Local validation passed for Terraform formatting and schema validation,
Git whitespace, and offline checks of IAM paths and conditions, protected
arguments and disabled defaults. Ruff passed. Pytest passed 231 tests and
skipped 3 Spark modules that require the Glue runtime.

The Bronze job contract has seven required arguments. Terraform fixes the
bucket and separate Landing and ETL table names. The authorized invoker
must validate the four per-run arguments against the same Landing batch.
The ETL `PUBLISHED` item is the authority for the Bronze manifest reference.

Activation requires verified script and ZIP revisions, an approved invoker,
validation of the Glue 5.0 committer within the IAM scope, and agreement on
published version retention and recovery from partial writes. Review any
runtime changes with Juan. Reserve batch 03 for the final demonstration.
With `phase2_glue_jobs = {}` and no drift, the only expected new resource
in a future authorized plan is `aws_dynamodb_table.etl_batches`.

See the [Glue infrastructure and IAM matrix](docs/architecture/phase2-glue-infrastructure.md)
and the [incremental handoff](docs/ingestion/incremental-handoff.md).

## Bronze incremental IAM review — checkpoint 168-B.4.4

The fixed table prefixes already cover nested Spark paths such as
`<table>/_temporary/...`. The deployed Glue 5.0 committer, its probes and
its cleanup actions remain to be verified. Terraform shares one Bronze
temporary prefix between the job and IAM and explicitly denies nested
`_published.json` writes and versioned reads. The Bronze code continues to
validate hexadecimal execution IDs. The IAM matrix and offline tests record
which paths the literal patterns allow, including nested table descendants.

Bronze incremental, Silver and Gold remain disabled. With empty
`phase2_glue_jobs` and no drift, the expected addition in a future authorized
plan is the independent ETL table with its name and ARN outputs. Table
creation and Glue activation require separate approvals. The pilot depends
on the approved artifact revision and verified script and ZIP metadata, an
approved invoker, and committer, concurrency and recovery evidence.

Local checks passed for Terraform formatting, Git whitespace and Ruff.
The AWS provider could not open its Unix socket inside the sandbox.
Terraform schema validation passed outside the sandbox with a clean
environment. The 56 offline audit tests passed. Full Pytest passed 287 tests
and skipped 3 Spark integration modules.

[IAM matrix, audit reconciliation and activation requirements](docs/architecture/phase2-glue-infrastructure.md)

## DynamoDB ETL deployment — checkpoint 168-B.8.1

Operator-reported deployment on `feat/bronze-etl-infrastructure` over
`ac72bac`: the plan contained 1 add, 0 changes and 0 destroys, with
`aws_dynamodb_table.etl_batches` as the only new resource. The saved plan was
reported as `bronze-etl-disabled.tfplan`; this documentation does not inspect
that file. Apply reported 1 added, 0 changed and 0 destroyed, completing in
9 seconds. The operator reported 28 managed resources afterward, in
`us-east-2`, with `phase2_glue_jobs = {}`.

The operator reported the ETL table ACTIVE, PAY_PER_REQUEST, keyed by String
`batch_id` and String `stage`, with SSE enabled (KMS), deletion protection
false, PITR disabled and TTL disabled. `ItemCount` was reported as 0; it is
an approximate service metric and must not be treated as an exact real-time
count. Strongly consistent reads reported Landing stages `lote_01/landing`
and `lote_02/landing` as `PUBLISHED`, while both ETL keys
`lote_01/bronze` and `lote_02/bronze` were null. Glue `list-jobs` reported
only the historical `ceiba-retail-lakehouse-dev-bronze` job; no incremental,
Silver or Gold job was activated. These are operator-reported results, not
independently queried results. Structured evidence:
[checkpoint evidence](docs/evidence/bronze-etl-infrastructure-validation.json).

The independent IAM audit approved the table-only plan and marked Bronze
activation NOT READY. Its 56 IAM tests are static policy-pattern tests, not
an AWS authorization evaluation. The earlier complete suite reported 287
passed and 3 skipped; Ruff passed with 70 files formatted, and Terraform fmt,
validate and `git diff --check` passed (validate was also confirmed by the
operator in WSL).

### Checkpoint 168-C requirements

Keep all Glue jobs disabled until the invoker is validated against a single
approved batch and rejects extra or altered arguments; verify the approved
script and ZIP revisions, object versions, hashes and ZIP import; test the
effective Glue 5.0 committer and its IAM needs; resolve isolation of DynamoDB
ETL access by `stage`; test concurrency, lease expiry/recovery and partial
S3/DynamoDB failures; and agree version retention, temporary/output cleanup
and recovery windows. Confirm effective AWS authorization separately from
the static IAM tests. Keep lote 03 reserved for the final demonstration.

## Monetary normalization regression — checkpoint 270

Local Glue 5.0 integration tests confirmed that equivalent JSON
numbers and decimal strings produce identical normalized Bronze
hashes and Silver business payloads.

Nine synthetic regression tests passed across two executions
(75.48 and 78.00 seconds). Real one-cent conflicts, invalid
precision, invalid values and required nulls were rejected.

The complete synthetic invoice family retained one invoice,
two details and two payments after deduplication. All three
financial totals reconciled exactly at COP 100000.25.

The production transformation and deduplication algorithms
remain unchanged. General Decimal normalization and
deduplication rules were approved by the project lead.

Validation of the four official invoice families remains
pending access to their authorized original records.
No specific quarantine or publication was authorized.

Evidence:
[Monetary normalization validation](docs/evidence/monetary-normalization-validation.json).

Development remains local. Dashboard feature development
is frozen. Batch 03 remains reserved for the final demonstration.

## Full warehouse storage benchmark — checkpoint 302

Local PostgreSQL 17.12 experiments evaluated two complete
dimensional models containing eight dimensions and four
fact tables, with 4,290,642 synthetic rows per model.

Physical optimization reduced initial relation storage
from 690.97 MiB to 567.12 MiB, saving 123.85 MiB (17.92%).

All twelve tables passed bidirectional EXCEPT ALL comparison
with zero row differences. Financial aggregates and invoice
family reconciliation passed.

Both models retained 12 primary keys, 11 foreign keys and
12 unique constraints. The optimized model added a CHECK
constraint enforcing a 32-byte binary customer hash.

A committed incremental experiment inserted 234,600 rows
and updated 100 existing invoices in approximately
12 seconds. The sampled optimized storage peak was
595.70 MiB, with 4,525,242 final rows.

A replay in an independent connection affected zero business
rows. Snapshots of affected records remained identical.
All 100 stale invoice versions were prevented from
overwriting current states.

These results demonstrate experimental logical idempotence,
not distributed publication idempotence or guaranteed
Neon storage capacity.

Production COPY, full-model failure recovery, API equivalence,
DynamoDB publication contracts and Glue integration remain
pending.

Reproduction instructions:
[scripts/benchmarks/README.md](scripts/benchmarks/README.md).

Structured evidence:
[Full warehouse benchmark](docs/evidence/full-warehouse-storage-benchmark.json).

No production algorithm or migration was changed.
No AWS job or remote migration was executed.
Batch 03 remains reserved for the final demonstration.

## Transactional ETL publication control — checkpoint 320

Implemented a deterministic publication identity and a
transactional DynamoDB control protocol for Silver.

The protocol separates CURRENT, LOCK and RUN records,
preserves the previous successful publication on failure,
and uses conditional revisions, leases and monotonic
fencing tokens to coordinate concurrent executions.

Lost transaction responses are recovered by reading
the exact persisted records and comparing their revisions
and contents against the intended writes.

Local validation:
- 89 automated tests passed in 1.41 seconds.
- Concurrent claims and expired lease recovery passed.
- Historical replay rejection passed.
- Published replay without additional writes passed.
- Lost claim, renewal, completion and failure responses passed.
- Unconfirmed transactions stop execution.
- Ruff validation passed.

Tests use an in-memory transactional simulator and
botocore Stubber. Real DynamoDB behavior remains unverified.

Silver publication remains disabled pending authorized
input binding, output verification and integration.
Gold remains disabled pending PostgreSQL recovery design.

No AWS resources were created or modified.
No remote database migration was executed.
Batch 03 remains untouched.

## Integración local Silver y Gold para el avance del 2 de diciembre

- Silver tiene un contrato versionado para inventario histórico, validación
  de referencias exactas para ambos lotes incrementales y publicación de
  salidas verificadas bajo el lease.
- Gold tiene un cargador diferencial para el modelo optimizado, un puntero
  transaccional de PostgreSQL y reconciliación posterior del recibo con
  DynamoDB. El puntero permite completar un intento ya confirmado en
  PostgreSQL sin aplicar sus filas otra vez.
- Los dos scripts Glue se empaquetan con un ZIP reproducible y permanecen
  deshabilitados para invocación oficial. Dashboard e infraestructura sin
  modificaciones en este avance.
- Verificación de esta sesión: Ruff y Git whitespace aprobados, 592 pruebas
  aprobadas y 67 omitidas. Las 158 pruebas unitarias de API agrupadas
  aprobaron. Dos builds produjeron los mismos tres artefactos.
- Integración física confirmada en Glue 5.0 y PostgreSQL local aislado:
  1 prueba aprobada en 198,30 s. Dos generaciones, nueve rutas HTTP 200
  por el handler, COP 50.000,00 y 50.000,02, claves sustitutas estables,
  replay idempotente y rechazo del replay antiguo. La prueba no indujo
  un fallo para verificar rollback. DynamoDB fue simulado.
- La entrega oficial depende de manifiestos Bronze autorizados, inventario
  histórico, política financiera y exclusiones autorizadas. Para el 9 de
  diciembre quedan el despliegue coordinado y Step Functions, la validación efectiva de
  IAM e inmutabilidad, capacidad de Neon y la demostración final reservada.

[Contratos, resultados y reproducción](docs/architecture/phase2-local-integration.md).

### Entrega técnica Silver — 2026-12-02

- Release `95b1051e2e34fa19383dac1b980615c9b495960c`. El invocador Glue verifica una
  aprobación S3 por versión y SHA-256, asociada al intento, commit,
  manifiesto de entrada, predecesor y vencimiento. Este release exige
  cuarentena vacía y se detiene ante exclusiones detectadas.
- Script y ZIP reproducidos en dos compilaciones idénticas. Importación
  desde ZIP y revisión embebida verificadas. 68 pruebas focalizadas
  aprobadas, además de Ruff y Git whitespace.
- Silver se entrega para revisión independiente de Gold. Para activar
  hacen falta las referencias oficiales, la aprobación persistida emitida
  por el principal autorizado y la revisión de IAM e inmutabilidad del
  staging. Sin ejecuciones AWS en esta sesión.

[Informe para Josué](docs/architecture/silver-release-handoff.md).

## Bronze incremental AWS validation — D19

Status: COMPLETED.

The EMRFS ancestor permission issue was resolved using
an isolated synthetic diagnostic and restricted S3
ListBucket permissions.

The diagnostic infrastructure was deployed and tested.
Its teardown remains pending.

The production Bronze incremental IAM policy was
validated through 66 successful IAM simulations.
All 12 original statements were preserved and two
restricted ancestor-listing statements were added.

Both authorized incremental batches completed:

| Batch | Glue | DynamoDB | Rows | Parquet files |
|---|---|---|---:|---:|
| lote_01 | SUCCEEDED | PUBLISHED | 236279 | 16 |
| lote_02 | SUCCEEDED | PUBLISHED | 235312 | 16 |
| Total | | | 471591 | 32 |

Independent validation confirmed manifest SHA-256,
exact S3 object versions, ETags, object sizes,
AES256 encryption, required Bronze metadata and
physical Parquet metadata row counts.

Historical Bronze and catalogs: 3872647 rows.
Combined Bronze: 4344238 rows before Silver deduplication.

Successful incremental runs consumed 544 DPU-seconds.
Estimated successful compute cost: USD 0.066489,
excluding failed attempts and diagnostic executions.

Evidence:
[Bronze incremental validation](docs/evidence/bronze-incremental-validation.json)

## Supporting infrastructure

- Customer HMAC secret metadata deployed.
- HMAC secret value provisioned and independently verified.
- Lambda Python 3.11 runtime deployed.
- Regional REST API Gateway deployed.
- Public GET /health validated.
- Analytical API routes remain disabled.
- Neon DW roles and secret access prepared.
- Remote dimensional migrations remain unauthorized.

Operational Terraform variable files remain local.
Diagnostic teardown and API TLS hardening remain pending.

## Avance 2 — outstanding integration

- Historical Bronze version-pinned input inventory.
- Final Silver and Gold runtime contracts.
- Independent Silver and Gold DynamoDB controls.
- Least-privilege execution roles.
- Reproducible Glue artifacts.
- Full-volume Silver and Gold execution.
- Optimized dimensional model publication to Neon.
- Real analytical endpoint verification.

Silver and Gold jobs remain disabled.
Batch 03 remains reserved for the final demonstration.

The second academic delivery is not yet complete.

## Silver and Gold infrastructure | D20.9

The feature branch prepares optional, independent DynamoDB controls,
separate Glue execution roles and scoped policies for Silver and Gold.
The existing Phase 2 Glue resource provides both jobs, disabled by default.
Silver is scoped to the verified historical sources and Bronze publications
for batches 01 and 02. Gold uses an approved version of the customer HMAC
secret. The checkpoint is local and includes no deployment or job execution.

The historical inventory candidate remains local and unpublished. Activation
depends on Juan's agreed historical inventory and publication contracts,
complete Glue entrypoints and approved reproducible artifacts. See the
[infrastructure and integration handoff](docs/architecture/silver-gold-infrastructure.md).


## Silver and Gold control deployment — D20.10

Both independent DynamoDB publication control tables
have been deployed and verified in AWS.

- Silver control: ACTIVE.
- Gold control: ACTIVE.
- PAY_PER_REQUEST billing.
- String partition key: pipeline_id.
- String sort key: record_id.
- Encryption enabled.
- TTL disabled.
- Both tables empty at deployment.
- Terraform apply: 2 added, 0 changed, 0 destroyed.
- Post-apply Terraform plan: no changes.

Silver and Gold Glue jobs remain disabled.
Their activation requires approved executable artifacts
and final runtime contracts.

Historical Bronze inventory validated locally:
17 sources, 29 Parquet files, 3872647 rows.

Historical inventory publication remains pending
the final Silver input contract.

[Control deployment evidence](docs/evidence/silver-gold-controls-validation.json)

Avance 2 remains incomplete until Silver, Gold,
Neon publication and a real analytical endpoint
have been validated.

### Silver revisado tras integrar origin/main — 2026-12-02

- Merge `a0440c2` incorpora `6131257` y preserva los hitos de ambas ramas.
- Release actualizado a `75bfc70abfa1c45e57d7e3476b2f865a3ac5578a` tras
  alinear el inventario histórico, su staging, los argumentos protegidos y
  el acceso de solo lectura a aprobaciones versionadas.
- Josué confirmó los controles Silver y Gold ACTIVE y los jobs deshabilitados.
  Las referencias oficiales y la activación siguen bajo su revisión.
- 220 pruebas agrupadas aprobadas, incluidas 101 focalizadas de Silver.
  Ruff, Git whitespace, Terraform formato y validación aprobados. Siete
  planes simulados aprobados. Dos compilaciones con hashes idénticos.
- Push Silver confirmado por el operador en `eed416e`.

[Informe actualizado para Josué](docs/architecture/silver-release-handoff.md).

### Entrega Gold — 2026-12-02

- Release `50e7efff79d08a504835934e03cc653a481e5ca4`, reproducido dos
  veces. El paquete de wheels se instaló con `--no-index` en CPython
  3.11 x86_64 y cargó psycopg 3.3.9 con implementación binaria.
- El invocador verifica aprobación versionada, control Silver, manifiesto
  e inventario. Terraform protege las versiones de HMAC y del secreto ETL,
  el control Silver, los wheels y la base temporal. Los jobs siguen
  deshabilitados. El release Silver publicado se conserva.
- En PostgreSQL 17.5 aislado se comprobó rollback antes del commit y
  recuperación después del commit. Los nueve endpoints funcionaron con el
  rol `ceiba_api`, que recibió denegación de lectura directa de clientes
  y de escritura. Se preservó `/dev` con 27 pruebas de proxy.
- 768 pruebas aprobaron y 13 se omitieron en la suite del host. La
  prueba física adicional aprobó en 1,07 s. Siete planes Terraform
  simulados y Ruff aprobaron.
- El operador confirmó la instalación y la importación del paquete en
  Glue 5.0 sin red, con 5 GB y 4 CPU. Resultado: `3.3.9 binary 180006`.
- Pendientes de activación: VersionId y aprobación oficiales, conectividad
  TLS, IAM efectivo, política financiera, capacidad y prueba del piloto.
  No hubo push ni cambios remotos.

[Entrega Gold y reproducción](docs/architecture/gold-release-handoff.md).

## Integración del release Silver | D21.2

El release Silver `75bfc70abfa1c45e57d7e3476b2f865a3ac5578a` se construyó
en un clon aislado. Los cuatro artefactos coinciden con la evidencia
corregida de Juan en `eed416eb02a42abbbc8ad088d59700192172b2d1`. El
inventario histórico oficial se validó localmente con 17 fuentes, 29
archivos y 3872647 filas. Los manifiestos de entrada y aprobación finales
requieren VersionId reales y aprobación del intento.

Terraform protege la tabla Bronze y la clave histórica, limita el rol Silver
y prepara la política de creación única para las referencias. Glue 5.0
requiere un SDK complementario para el PUT condicional del manifiesto.
La operación de Silver sigue pendiente de aprobación y verificación en AWS.
Silver y Gold permanecen deshabilitados.

[Contrato operativo y secuencia autorizable](docs/architecture/d21-2-silver-deployment.md)

## Roles operativos Silver | D21.3.3

Terraform prepara los roles independientes de publicación, aprobación e
invocación. Los tres confían en `role/managed/AccountFullAccessRole` de la
cuenta y usan perfiles STS derivados de `ceiba`. El primer Plan real
confirmó 6 altas, 1 cambio de política S3 y 0 bajas. El cambio protege las
referencias Silver antes de publicar. Los jobs Silver y Gold siguen
deshabilitados.

La activación posterior añade siete recursos Silver y guarda los VersionId
en una configuración Terraform independiente de Bronze. Sigue pendiente
autorizar los dos Apply, la publicación de entradas y aprobación, y el
primer intento Silver. [Procedimiento operativo](docs/architecture/d21-2-silver-deployment.md)

## Silver · corrección de bootstrap | D21.4.7

El primer intento del job desplegado falló en el instalador de dependencias.
Glue y CloudWatch confirmaron el conflicto del SDK complementario 1.35.2
con Glue 5.0 y el fallo de resolución offline de jmespath. La partición
Silver de DynamoDB seguía vacía y las rutas consultadas en S3 no contenían
resultados parciales.

La revisión `80c90428241eb146f3c797a2d08875240d6957e4` conserva el SDK
nativo y genera PUT condicional firmado con checksum SHA-256. Dos builds
locales coincidieron y la prueba de transporte pasó con boto3 y botocore
1.34.131. El plan de protección confirmó 0 altas, 4 cambios y 0 bajas.
La comprobación de activación con VersionId sintéticos confirmó tres
cambios en sitio adicionales.
Quedan pendientes los Apply autorizados, la publicación del release
corregido y un intento nuevo con su propia aprobación.

[Evidencia y comandos de recuperación](docs/architecture/d21-4-7-silver-bootstrap.md)

## Integración definitiva Silver y Gold · D21.4.17

La rama local `feat/activate-silver` avanzó a la base existente
`5062eb911ae092bd7a1187c97ba6e7a2d892bed3`. Los dos parches aprobados
quedaron reconciliados con las modificaciones locales. El release oficial
queda pendiente de registrar la integración con sus autorías y construir
desde el commit resultante.

AWS confirmó el segundo intento Silver como `TIMEOUT` a los 900 segundos,
con 1801 DPU-seconds. En la lectura de las 07:39:14 UTC, el LOCK conservaba
fencing 1 y el RUN seguía en `IN_PROGRESS`, con generación esperada 0 y
sin CURRENT. S3 conservaba los 61 archivos de staging y registraba cero
objetos o versiones de salida. Transcurrió el vencimiento registrado
(07:45:51 UTC). La sesión de AWS expiró antes de la lectura posterior y el
plan real. Volver a autenticar el perfil `ceiba` para comprobar el estado
vigente y planificar.

La preparación local conserva un único adaptador S3 para los dos jobs y
retiene las dos relaciones Spark aprobadas en `MEMORY_AND_DISK`. Los
planes simulados cubren protección de la nueva revisión y activación con
Glue 5.0, SDK nativo, cuatro G.1X durante 30 minutos y un prefijo de
eventos Spark privado.

[Procedimiento, validación y comandos del tercer intento](docs/architecture/d21-4-17-silver-timeout.md).


## D23.5.3.C.4 — Validación oficial Monthly 017

- Migración 017 instalada y verificada en Neon sobre Gold G1.
- 71.767 agregados; 24 meses conciliados; cero diferencias.
- Reconstrucción inicial: 23,696 s.
- Idempotencia: 167 ms.
- Almacenamiento auxiliar: 8.062 MiB de 100 MiB.
- Benchmark SQL: 36/36 dentro de los objetivos de 5/8 s.
- Benchmark HTTP: 36/36 dentro del presupuesto de 15 s.
- Los objetivos HTTP de referencia no se cumplieron integralmente.
- Auditoría local de evidencias reportada: 54/54 PASS.
- Vercel extremo a extremo: pendiente.
- Integración Git selectiva: pendiente.
- Fase B: pendiente de Go/No-Go.
- Lote 03 original: reservado hasta la sustentación;
  carga y procesamiento no autorizados.
- Auditoría independiente de preservación del lote 03: pendiente.

[Informe oficial](docs/architecture/d23-5-3-c4-monthly-017-neon.md) |
[Evidencia consolidada](docs/evidence/d23-5-3-c4-monthly-017-neon.json).

## D23.5.3.C.5 — Validacion local de integracion final

Estado: PASS_LOCAL_WITH_DEPLOYMENT_PENDING.

### Implementacion y publicaciones

- D.3 desplegado previamente en AWS.
- Migracion 017 instalada oficialmente en Neon.
- Gold G1 y Silver G1 preservadas.
- Monthly contiene 71.767 agregados.
- Diez commits publicados en la rama de integracion.
- Commit remoto verificado: 37ec494.
- Rama main preservada.

### Auditoria de preservacion

- Landing y Bronze sin referencias detectadas al lote 03.
- Controles DynamoDB consultados sin registros del lote 03.
- Silver y Gold G1 verificados mediante manifiestos
  versionados y SHA-256.
- Auditoria complementaria: 31/31 controles aprobados.
- Step Functions sin ejecuciones visibles.
- Neon G1 y Monthly 017 preservados.
- Alcance limitado a registros e historiales disponibles.

### Correcciones locales

- Recuperacion Landing mediante FAILED_RETRYABLE.
- Transicion condicional protegida por propiedad y fencing.
- Conservacion del ValueError original.
- Tres pruebas sinteticas de regresion aprobadas.
- Fixtures de aprobaciones negativas corregidos.

### Validaciones locales finales

- Pytest dirigido: 353 aprobadas, cero fallos.
- Duracion: 34,92 segundos.
- Once suites unitarias ejecutadas.
- Terraform simulado: 5 aprobadas, cero fallos.
- Terraform validate: PASS.
- Ruff y formato de seis archivos Python: PASS.
- Formato de siete archivos Terraform: PASS.
- Git diff --check: PASS.

Las pruebas Terraform se ejecutaron en copia temporal,
con proveedor AWS simulado, sin estado real y sin
autocarga de variables locales Silver.

### Observaciones y restricciones

- La correspondencia entre operational_identity_userids
  de D.3 y las variables locales Silver no esta verificada.
- silver-release.auto.tfvars.json permanece intacto y
  debe excluirse de los commits.
- Las correcciones Python locales requieren sincronizacion
  posterior de los artefactos desplegados.
- La advertencia expected_bucket_owner queda documentada.
- La validacion HTTP obtuvo 36 respuestas satisfactorias
  dentro de 15 segundos, con objetivos de referencia
  5/8 segundos no cumplidos integralmente.
- La validacion real OIDC y extremo a extremo sigue pendiente.
- La suite completa del repositorio no ha sido certificada.

### Siguiente intervencion

Preparar integracion Git selectiva y verificar la
configuracion efectiva antes de cualquier despliegue.

El lote 03 original permanece reservado exclusivamente
para la sustentacion. No se autoriza carga, procesamiento,
ejecucion incremental ni publicacion G2.

Fase B: no autorizada.

## D23.5.3.C.6 — Sincronizacion definitiva AWS

Estado: PASS_DEPLOYMENT_VERIFIED.

### Resultados definitivos

- Codigo fuente publicado: cca7ffc.
- Pytest dirigido: 353/353.
- Terraform simulado: 5/5.
- Identidades operativas IAM: 2/2.
- Fuentes del artefacto verificadas: 92.
- Drift conciliado: 6/6 atributos.
- Preflight de despliegue: 20/20.
- Terraform apply: 0 creados, 2 actualizados, 0 destruidos.
- Verificacion postdeployment: 37/37.
- Lambda Control y Lambda Landing sincronizadas.

### Artefacto desplegado

SHA-256:

`5954c88d162e25381abeab1b445c34380329c51738811a21e08dd812635522a5`

Artefacto construido desde el commit:

`cca7ffc6f36b543530d06b5e5cd4ecf20829ebe1`

La revision operativa D.3 permanece preservada.

### Preservacion operativa

- Runtime, handler, arquitectura, memoria y timeout preservados.
- Roles IAM y variables de entorno preservados.
- Step Functions STANDARD activa, con definicion preservada.
- Sin ejecuciones activas durante las verificaciones.
- Silver G1 y Gold G1 preservadas.
- Configuracion privada Silver intacta.
- ZIP historico D.3 conservado para eventual recuperacion.
- No se autoriza una reversion automatica.

### Evidencias privadas

Directorio de referencia:

`~/.local/state/ceiba/d2353-workflow-sync-c6/`

- artifact-verification.json
- final-deployment-preflight.json
- deployment-authorization.json
- deployment-result.json
- postdeployment-verification.json
- infrastructure-closure.json

Los archivos privados y planes Terraform no deben
incorporarse al repositorio.

### Actividades pendientes

- Validacion real de Vercel OIDC y AWS STS.
- Validacion integral de API Gateway y dashboard G1.
- Evaluacion de objetivos de latencia HTTP.
- Go/No-Go academico y operativo.
- Preparacion y ensayo de sustentacion.

La sincronizacion verificada no constituye una prueba
funcional del workflow incremental.

Fase B: no autorizada.

El lote 03 original permanece reservado exclusivamente
para la sustentacion.

## D23.5.3.C.8 / C.9 - Stable catalog and monthly integration

- Versioned G1 catalog verification: PASS, 14/14.
- Stable Silver catalog: 17 tables.
- Stable Gold catalog: 12 tables.
- Versioned catalog: 29 tables preserved.
- Stable catalog deployment: PASS_STABLE_CATALOG_DEPLOYED.
- Athena Silver and Gold invoice counts: 727721 each.
- Gold sales records: 2658236.
- Catalog and Bronze targeted unit tests: 17 passed.
- Stable catalog default permissions aligned with Terraform.
- Monthly SQL migration 017 preserves integration contract 016.
- Terraform semantic review: PASS, 15/15.
- Monthly integration deployment:
  PASS_MONTHLY_INTEGRATION_ENABLED.
- Gold Glue protected monthly integration flag enabled.
- Coordination Lambda configuration synchronized.
- Lambda code and Silver/Gold G1 preserved.
- Stable catalog G2 refresh documented as an operator step.
- Stable catalog multi-table updates are not atomic.
- Effective access audit and independent OIDC/STS/SigV4
  verification remain pending.
- G2 runtime execution and final reconciliation remain pending.
- Phase B and original lot 03 processing remain unauthorized.

Operational variables for subsequent authorized plans:
`~/.local/state/ceiba/d2353-monthly-c9/monthly-enabled.tfvars.json`.

Use the enabled monthly configuration instead of the
historical C6 variables. Keep all historical publication seals.

## D23.5.3.C.10 - Final technical readiness

Decision: GO_READY_FOR_DEMO.

- Final infrastructure preflight: PASS, 12/12.
- Monthly integration deployment: PASS.
- Deployed Gold monthly contract: PASS.
- Three deployed Gold modules match local source.
- Independent API/SQL sales summary reconciliation: PASS.
- Independent API/SQL payment reconciliation: PASS.
- Official Silver and Gold G1 preserved.
- Vercel benchmark evidence reviewed: PASS.
- Dashboard publication-aware refresh reviewed in source.
- Security: PASS_WITH_OBSERVABILITY_LIMITATION.
- 21 successful STS events observed.
- Nine commercial API routes protected by AWS_IAM.

Limitations:

- Historical API Gateway access logs unavailable.
- Historical Vercel response bodies unavailable.
- Product KPIs were not independently reconciled in full.
- Effective access audit was not exhaustive.
- Stable catalog refresh requires an operator step.
- Multi-table stable catalog updates are not atomic.
- G2 has not been executed.

The original lot 03 remains reserved for the live
demonstration. Execution requires explicit authorization
and a fresh operational preflight.
