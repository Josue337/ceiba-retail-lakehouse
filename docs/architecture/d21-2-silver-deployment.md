# D21.2 · Integración y despliegue de Silver

Este documento conserva la integración original. El fallo de bootstrap y
los comandos para reactivar Silver están en
[D21.4.7 · Recuperación del bootstrap](d21-4-7-silver-bootstrap.md).

El release auditado es `75bfc70abfa1c45e57d7e3476b2f865a3ac5578a` sobre
`6131257803c1013a2062a1290181d29b15576339`. La evidencia corregida está en
`eed416eb02a42abbbc8ad088d59700192172b2d1`. El checkout del release todavía
contiene el handoff y los hashes de `95b1051`. Usar los tamaños y hashes
verificados de D21.2. La prueba física registrada en el handoff cubrió la ruta
local en `2ee4996`.

## Artefactos y documentos

| Archivo local | Bytes | SHA-256 |
| --- | ---: | --- |
| `a/ceiba_silver_job.py` | 141 | `9eee51373b913c3702ce1cd3f231e4a756562f7c6ac524c74c84c79257499101` |
| `a/ceiba_silver_lib.zip` | 77697 | `6e1130f176ce0c8351a9137ceae21b0dc294c208950ebee6f9acb486c05292f2` |
| `a/release.json` | 382 | `46daab7c9c5adc1ea9c68d56760fec655b3b811b21b461b8ac45023999f32f76` |
| `quarantine-empty.json` | 78 | `d33ae7792c2f00b6a4f3c2e994a4871269404bd72d71f5ae11b504580f6e1f79` |
| `ceiba_silver_sdk.gluewheels.zip` | 12615519 | `68df5c50a2c25a3cc8171d3f39a4fdc07246ee9ba0027c57d701dae0bba0e5f4` |

El paquete complementario incorpora boto3 y botocore 1.35.2, la primera
versión de botocore con `IfNoneMatch` en el modelo S3 `PutObject`. Glue
5.0 trae 1.34.131. Se comprobó la diferencia en ambos wheels y se probó
`put_manifest` del ZIP de Juan con 1.35.2 y s3transfer 0.10.2, la versión
preinstalada por Glue. `--no-index` evita resolución desde PyPI en el job.
La instalación administrada de Glue se comprobará durante la ejecución
autorizada. [Módulos y wheels en Glue](https://docs.aws.amazon.com/glue/latest/dg/aws-glue-programming-python-libraries.html)
[Changelog de botocore 1.35.2](https://raw.githubusercontent.com/boto/botocore/1.35.2/CHANGELOG.rst)

| Documento | Archivo local en `manifests/` | Clave S3 y contrato |
| --- | --- | --- |
| Histórico | `historical-inventory.json` | `bronze/manifests/historical/<sha256-del-json>.json`. Claves exactas `schema_version`, `stage=bronze-historical-inventory`, `contract_sha256`, `sources`. Cada fuente contiene `rows` y objetos con `key`, `version_id`, `size_bytes`, `etag`. |
| Evidencia histórica | `historical-inventory-evidence.json` | Copia byte por byte del candidato local. Conserva SHA-256 y filas por Parquet, manifiestos originales, VersionId, ETag, agregados y estado original de autorización. |
| Cuarentena | `quarantine-empty.json` | `manifests/authorizations/silver-empty-<revision>.json`. Claves exactas `schema_version`, `stage=silver-quarantine-authorization`, `keys: []`. Una exclusión detectada detiene la publicación. |
| Entrada Silver | `silver-input.json` | `manifests/silver-input/<sha256-del-json>.json`. Claves exactas `schema_version`, `stage=silver-input`, `sources` y `quarantine_authorization`. Las fuentes `historical`, `01`, `02` contienen `manifest_key`, `manifest_version_id`, `manifest_sha256`. Cuarentena contiene `key`, `version_id`, `sha256`. |
| Aprobación | `approval-<execution_id>.json` | `manifests/silver-approvals/<revision>/<execution_id>.json`. Claves exactas `schema_version`, `stage=silver-release-approval`, `job_name`, `execution_id`, `bronze_control_table`, `etl_control_table`, `identity`, `expires_at`. La identidad usa manifiesto versionado, bucket, propietario, revisión, generación y huella predecesora. |

Todos los documentos del contrato usan `schema_version=1.0.0`. El SHA-256
canónico del contrato Landing es
`4e7ae3dbc6cb23a3cf6d7b0982610fd6f40603a84c2d876d799316d3873ad19e`.
El inventario preparado tiene 17 fuentes, 29 archivos, 3872647 filas,
382508334 bytes y SHA-256
`d64dd604578f68270a2915bb394eb43659e8d2d89b2363e9b4a92306a1bf5ff5`.
`bronze-input-references.json` conserva las tuplas oficiales de los dos
incrementales publicados, 32 archivos y 471591 filas. Silver verificará sus
controles Bronze con lecturas consistentes. La evidencia y los recibos con
VersionId se mantienen en el directorio local privado.

## Glue e IAM

| Clase | Argumentos efectivos |
| --- | --- |
| Glue | `--JOB_NAME=ceiba-retail-lakehouse-dev-silver`. |
| Protegidos para el código | `--bucket`, `--bucket_owner`, `--etl_control_table=ceiba-retail-lakehouse-dev-silver-control`, `--bronze_control_table=ceiba-retail-lakehouse-dev-etl-batches`, `--historical_inventory_key`, `--artifact_revision`. |
| Protegidos para Glue y Spark | `--scriptLocation`, `--extra-py-files`, `--additional-python-modules`, `--python-modules-installer-option=--no-index`, `--TempDir=s3://<bucket>/artifacts/temp/silver/`, `--job-language=python`, `--job-bookmark-option=job-bookmark-disable`, `--enable-spark-ui=false`, `--custom-logGroup-prefix=/aws-glue/jobs/ceiba-retail-lakehouse-dev-silver`, `--enable-s3-parquet-optimized-committer=true`. |
| Por intento | `--execution_id`, `--input_manifest_key`, `--input_manifest_version_id`, `--input_manifest_sha256`, `--approval_version_id`, `--approval_sha256`. |

`Command.ScriptLocation`, ZIP y SDK apuntan a `artifacts/silver/<revision>/`.
El job usa Glue 5.0, dos workers G.1X, 15 minutos, concurrencia 1, cero
reintentos y cola deshabilitada.

- Bronze incremental permite `GetItem` sobre lotes 01 y 02, `GetObject`
  para HEAD de Parquet vigente, `ListBucket` sobre las ocho tablas publicadas
  y `GetObjectVersion` para manifiestos y Parquet. Histórico se copia desde
  versiones exactas, por ETag, con un máximo de 5000000000 bytes por copia.
- Silver otorga `GetItem` en transacciones de lectura y `PutItem` en
  transacciones de escritura. `ConditionCheckItem` autoriza la
  suboperación transaccional de comprobación. El ámbito es `silver-control`,
  con LeadingKeys `ceiba-retail`. El rol de Glue confía en el job Silver de
  la cuenta. [Permisos de transacciones DynamoDB](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/transaction-apis-iam.html)
- Los manifiestos de entrada, la cuarentena, el histórico y las aprobaciones
  se leen por VersionId y hash. El ámbito de aprobaciones es la revisión
  exacta. El rol tiene lectura de los artefactos exactos por clave porque Glue
  los carga por URI. El lanzador compara las versiones vigentes y los bytes.
- Las escrituras del job se limitan a
  `silver/_staging/execution_id=<id>/lote={historical,01,02}/`,
  `silver/runs/execution_id=<id>/` y `artifacts/temp/silver/`. EMRFS
  dispone de lectura de marcadores y sondeos acotados de directorios.
  El rol puede borrar objetos solo en temporales y abortar multipart dentro
  de sus rutas. El lanzador restringe la sesión a las rutas del ID efectivo.
  Los grupos CloudWatch `error` y `output` son propios de Silver.
- La política del bucket se despliega con los roles operativos. Exige
  `If-None-Match: *` en los artefactos y documentos Silver protegidos,
  incluido el manifiesto de salida. El publicador es el único escritor de
  las entradas del release, y el aprobador es el único escritor de las
  aprobaciones. Staging y runs se reservan para el rol de ejecución de Glue
  y se protegen contra el borrado. La regla de creación condicional excluye
  staging y los Parquet para permitir `CopyObject` y multipart. La única
  ruta Bronze afectada es la clave exacta del inventario nuevo de este
  release. Los datos Bronze y sus manifiestos de publicación quedan fuera
  de esas reglas. Staging usa `CopyObject` sin una precondición del destino.
  Confirmar el comportamiento de EMRFS y del committer durante el piloto.
  [Escrituras condicionales en S3](https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes-enforce.html)
- El rol Silver carece de permisos sobre Landing, lote 03, Gold y Secrets
  Manager. La política del bucket protege las referencias Silver. Las
  versiones Bronze que se vuelvan no vigentes siguen sujetas al ciclo de
  vida existente de 30 días. Mantener publicadas las referencias Bronze
  durante la ventana aprobada. Una denegación IAM de borrado no detiene S3
  Lifecycle. [S3 Lifecycle y políticas de bucket](https://docs.aws.amazon.com/AmazonS3/latest/userguide/object-lifecycle-mgmt.html)

El lease usa el mismo `execution_id` que el staging y la salida. El job
valida aprobación, hashes y cuarentena, reclama `LOCK`, renueva durante la
corrida y vuelve a comprobar inventarios y conteos antes de escribir el
manifiesto. La transacción valida propietario, fencing token, lease y
predecesor, y actualiza `RUN#<fingerprint>`, `CURRENT` y `LOCK`.
Aceptar la publicación solo al coincidir la tupla S3 del RUN publicado con
CURRENT. Si Glue falla antes de completar, un manifiesto huérfano queda fuera
de la publicación. Revisar el estado real antes de reintentar. Ante una
interrupción abrupta, esperar a la expiración del lease de hasta 3600 s.
Un reintento autorizado requiere ID y aprobación nuevos. Si la transacción
ya publicó, verificar la evidencia del intento existente.

## Roles operativos · D21.3.3

Los roles `ceiba-retail-lakehouse-dev-silver-{publisher,approver,invoker}`
confían únicamente en `arn:aws:iam::<cuenta>:role/managed/AccountFullAccessRole`
para `sts:AssumeRole`, con sesiones de hasta 3600 segundos. El perfil
`ceiba` usa AWS Login como fuente de credenciales temporales. Las tres
sesiones separan permisos, aunque el operador con el rol fuente puede asumir
las tres. Cada escritura sigue requiriendo su autorización explícita.

| Rol | S3 en el bucket del proyecto | DynamoDB | Glue |
| --- | --- | --- | --- |
| `silver-publisher` | Versionado del bucket. Creación condicional, HEAD y lectura de versión de los cuatro artefactos, inventario histórico exacto, cuarentena de la revisión y manifiesto de entrada de 64 caracteres de hash. | `GetItem` de lote 01 y 02 en `etl-batches`. | — |
| `silver-approver` | Versionado del bucket. Creación condicional, HEAD y lectura de versión de aprobaciones de la revisión. Lectura por versión del inventario, cuarentena y manifiesto de entrada. | Las mismas lecturas Bronze. `GetItem` transaccional en `silver-control`, para la clave `ceiba-retail`. | — |
| `silver-invoker` | Versionado del bucket. HEAD y lectura por versión de artefactos. Lecturas por versión de entradas, aprobación y `_published.json` de runs Silver. | Las mismas lecturas Bronze y Silver del aprobador. | `GetJob`, `GetJobRuns`, `GetJobRun` y `StartJobRun`, solo para `ceiba-retail-lakehouse-dev-silver`. |

Las políticas operativas excluyen IAM, escritura de controles, Secrets Manager,
modificación de jobs, Gold y lote 03. `dynamodb:GetItem` es el permiso IAM
subyacente para `TransactGetItems`. Los comodines de longitud fija en S3
acotan los nombres. La validación hexadecimal y de contenido la hace el
lanzador. IAM delimita el ARN de `StartJobRun`. El comando `ops start`
valida los argumentos y envía la política de sesión por intento. Usar ese
comando para el inicio autorizado y conservar separados los perfiles de
operación y despliegue. [Permisos de Glue](https://docs.aws.amazon.com/service-authorization/latest/reference/list_glue.html) [IAM y transacciones DynamoDB](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/transaction-apis-iam.html)

## Secuencia operativa

Ejecutar desde la raíz del repositorio en Bash. Mantener la misma sesión
hasta finalizar o recuperar el ID de intento desde los recibos. AWS CLI y
boto3 del entorno bloqueado admiten AWS Login. Renovar el login de
`ceiba` con `aws login --profile ceiba` si ha vencido. [AWS Login](https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-sign-in.html) [Perfiles de rol](https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-role.html)

### 1. Plan de roles, Apply autorizado y perfiles STS

```bash
set -euo pipefail
umask 077
unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN
export AWS_PROFILE=ceiba AWS_REGION=us-east-2 AWS_DEFAULT_REGION=us-east-2
export UV_CACHE_DIR="${UV_CACHE_DIR:-${XDG_CACHE_HOME:-$HOME/.cache}/uv}"
prefix=ceiba-retail-lakehouse-dev
owner=$(aws sts get-caller-identity --profile ceiba --query Account --output text)
source_arn=$(aws sts get-caller-identity --profile ceiba --query Arn --output text)
[[ "$source_arn" == "arn:aws:sts::$owner:assumed-role/AccountFullAccessRole/"* ]]
trust_arn=$(aws iam get-role --profile ceiba --role-name AccountFullAccessRole \
  --query Role.Arn --output text)
test "$trust_arn" = "arn:aws:iam::$owner:role/managed/AccountFullAccessRole"
bucket="$prefix-$owner"

ops_state="${XDG_STATE_HOME:-$HOME/.local/state}/ceiba/silver/d21.2"
release="$ops_state/release"
work="$ops_state/manifests"
mkdir -p -m 700 "$ops_state" "$release" "$work"
tf() { terraform -chdir=infrastructure "$@"; }
simulate() {
  uv run --offline --no-sync python -u scripts/simulate_silver_iam.py \
    --profile ceiba --owner "$owner" "$@"
}

# Usar el correo ya configurado en el presupuesto para evitar cambios ajenos.
if [[ -z "${TF_VAR_budget_alert_email:-}" ]]; then
  read -rs -p 'Correo del presupuesto Terraform existente: ' TF_VAR_budget_alert_email
  printf '
'
fi
export TF_VAR_budget_alert_email
tf init -input=false -lockfile=readonly
test ! -e infrastructure/silver-release.auto.tfvars.json
tf plan -input=false -out="$ops_state/roles.tfplan"
tf show -json "$ops_state/roles.tfplan" | simulate --operators
```

El plan debe contener **6 altas, 1 cambio y 0 bajas**. Son tres roles, tres
políticas inline y la actualización de la política S3. El simulador valida
las direcciones exactas, la confianza y reglas positivas y negativas. Silver
y Gold siguen deshabilitados en esta etapa. Ante cambios ajenos, detenerse y
revisar el plan completo.

```bash
# Ejecutar únicamente tras aprobar el plan guardado y autorizar Apply.
tf apply -input=false "$ops_state/roles.tfplan"

# Configuración manual de perfiles después de Apply.
for kind in publisher approver invoker; do
  role="$prefix-silver-$kind"
  profile="ceiba-silver-$kind"
  aws configure set source_profile ceiba --profile "$profile"
  aws configure set role_arn "arn:aws:iam::$owner:role/$role" --profile "$profile"
  aws configure set region us-east-2 --profile "$profile"
  aws configure set duration_seconds 3600 --profile "$profile"
  arn=$(aws sts get-caller-identity --profile "$profile" --query Arn --output text)
  [[ "$arn" == "arn:aws:sts::$owner:assumed-role/$role/"* ]]
  printf '%s\n' "$arn"
done

simulate --operators --deployed
aws s3api get-bucket-policy --profile ceiba --bucket "$bucket" \
  --expected-bucket-owner "$owner" --query Policy --output text
```

Si IAM acaba de crear los roles y una asunción o simulación falla por
propagación, repetir la verificación antes de publicar.

### 2. Publicación autorizada y activación de Glue Silver

```bash
verified=/tmp/ceiba-silver-d21.2.cl7EVX
cp -a "$verified"/{a,spark,ceiba_silver_sdk.gluewheels.zip,quarantine-empty.json} "$release/"
cp -a "$verified"/manifests/{historical-inventory.json,quarantine-empty.json,bronze-input-references.json} "$work/"
export PYTHONPATH="$release/a/ceiba_silver_lib.zip:$release/spark"
ops() {
  uv run --offline --no-sync python scripts/silver_release_ops.py \
    "$1" --release "$release" --work "$work" "${@:2}"
}
execution_id=$(uv run --offline --no-sync python -c 'from uuid import uuid4; print(uuid4().hex)')
printf '%s\n' "$execution_id"

# Ejecutar tras autorización explícita de publicación.
ops publish-inputs --authorized-write --profile ceiba-silver-publisher \
  --execution-id "$execution_id" --bucket "$bucket" --owner "$owner"

ops activation --terraform-config infrastructure/silver-release.auto.tfvars.json
tf plan -input=false -out="$ops_state/silver.tfplan"
tf show -json "$ops_state/silver.tfplan" | simulate
```

```bash
# Ejecutar únicamente tras aprobar este segundo plan y autorizar Apply.
tf apply -input=false "$ops_state/silver.tfplan"
simulate --deployed
```

El publicador verifica los bytes locales y las versiones S3. Los PUT
incluyen propietario esperado, SSE-S3 AES256, SHA-256 y `If-None-Match: *`.
Ante 412, el script acepta únicamente una versión vigente con bytes
idénticos. Con los VersionId del inventario y la cuarentena compone la
entrada y revisa las referencias contra los controles Bronze. El segundo
plan debe tener **7 altas, 0 cambios y 0 bajas**. Son el job Silver, su rol,
su política inline, la política administrada de entrada, la asociación de
esa política y dos grupos de logs.

Conservar `infrastructure/silver-operations.auto.tfvars` y
`infrastructure/silver-release.auto.tfvars.json` para planes posteriores y
respaldar la configuración junto al estado de Terraform. Este segundo
archivo puede versionarse tras la aprobación. Solo tiene los dos VersionId
de los artefactos, se carga automáticamente y no sobrescribe la
configuración de Bronze. Conservar los recibos en `$ops_state`. Los planes
guardados y el state se mantienen privados.

### 3. Aprobación versionada, ejecución y verificación

```bash
approver_arn="arn:aws:iam::$owner:role/$prefix-silver-approver"
read -r -p 'Vencimiento aprobado (Unix UTC): ' approval_expires_at
ops draft-approval --profile ceiba-silver-approver \
  --execution-id "$execution_id" --expires-at "$approval_expires_at"
cat "$work/approval-$execution_id.json"
```

```bash
# Ejecutar tras revisar el borrador y autorizar el PUT de la aprobación.
ops publish-approval --authorized-write --profile ceiba-silver-approver \
  --execution-id "$execution_id" --approver "$approver_arn"
```

```bash
# Ejecutar tras autorizar StartJobRun y el límite de dos G.1X por 15 minutos.
run_id=$(ops start --authorized-write --profile ceiba-silver-invoker \
  --execution-id "$execution_id")
while true; do
  state=$(aws glue get-job-run --profile ceiba-silver-invoker \
    --job-name "$prefix-silver" --run-id "$run_id" --query JobRun.JobRunState --output text)
  printf '%s %s\n' "$run_id" "$state"
  case "$state" in
    SUCCEEDED) break ;;
    STOPPED|FAILED|TIMEOUT|ERROR|EXPIRED) exit 1 ;;
  esac
  sleep 15
done
ops verify-output --profile ceiba-silver-invoker --execution-id "$execution_id"
```

El primer borrador se basa en ausencia de `CURRENT`, generación 0 y
predecesor `null`. El job verifica la aprobación por versión y hash.
Si se pierde la respuesta de inicio, consultar los runs por ID de intento
antes de volver a iniciar.

```bash
aws glue get-job-runs --profile ceiba-silver-invoker --job-name "$prefix-silver" \
  --query "JobRuns[?Arguments.\"--execution_id\"=='$execution_id'].[Id,JobRunState]" --output table
```

Aceptar la corrida cuando Glue indique `SUCCEEDED` y el verificador
confirme que `CURRENT`, `RUN` y el manifiesto de salida coinciden.
Consultar los logs del job con el perfil de despliegue si falla. Para un
nuevo intento autorizado, esperar la liberación o expiración del lease y
obtener un ID y una aprobación nuevos.

## Estado de la intervención

El primer Plan real confirmó 6 altas, 1 cambio y 0 bajas. Pasaron 48
evaluaciones IAM por rol y 16 evaluaciones de condiciones S3 sobre el plan.
La comparación con VersionId sintéticos confirmó que la activación añade
siete recursos Silver y conserva Bronze. Pasaron 37 evaluaciones del rol
de ejecución de Glue. Los roles y el piloto siguen pendientes de los
pasos autorizados anteriores. Gold y lote 03 quedan fuera de esta
intervención.
