# D21.4.7 · Recuperación del bootstrap de Silver

## Evidencia en AWS

Glue reportó `FAILED` para `dc7c986ed8e94e72bece7864dea1eef7` y
`jr_06d30125e3604fc6d6c383288169eeefdd75fdc8c12aff4f5c95a3881e461a76`.
Registró 37 segundos de ejecución y 75 DPU-seconds. El stream del run en
`/aws-glue/jobs/ceiba-retail-lakehouse-dev-silver/error` muestra que Glue
descargó el ZIP de wheels, procesó boto3 y botocore 1.35.2 con
`--no-index` y falló durante la resolución offline de `jmespath<2.0`.
`amzn-awsgluelibs 5.0.1218` exige boto3 1.34.131 y `aiobotocore 2.13.1`
exige botocore >=1.34.70 y <1.34.132. Agregar el wheel de jmespath dejaría
ambos conflictos. El fallo se produjo antes de ejecutar el entrypoint Silver.

Una lectura consistente de la partición `ceiba-retail` de `silver-control`
devolvió cero registros, incluidos `CURRENT`, `LOCK` y los `RUN#…`.
Las consultas S3 del prefijo de ese intento en staging y runs, y del prefijo
compartido `artifacts/temp/silver/`, devolvieron cero versiones, marcadores
de borrado y cargas multipart. La recuperación parte de generación 0 y
conserva las publicaciones de entrada y la aprobación anterior como evidencia.

## Solución y revisión reproducible

La revisión `80c90428241eb146f3c797a2d08875240d6957e4` deriva del release
Silver `75bfc70abfa1c45e57d7e3476b2f865a3ac5578a`, del SHA-256 del ZIP
original y del parche revisado. El constructor toma los primeros 40
caracteres del SHA-256 para conservar el formato de `artifact_revision`.
La revisión identifica los artefactos de recuperación y se genera sin crear
un commit. Dos builds independientes produjeron los mismos bytes. Se
compararon las 57 entradas del ZIP con el original y solo cambió el
entrypoint de Silver. Los tamaños y hashes completos están en el
[registro del release](../evidence/silver-bootstrap-release.json).

El [parche separado](../../scripts/silver_bootstrap.patch) afecta únicamente
a `pipelines/silver/glue_job.py` dentro del ZIP. Coordinar su incorporación
al código fuente con Juan David Guzman Perez. Mantiene su implementación
`pipelines/common/versioned_output.py` y el contrato de publicaciones.
El cliente Silver añade `ChecksumSHA256` al PUT condicional. Con botocore
1.34.131 traslada la condición al encabezado en `before-call.s3.PutObject`
antes de que botocore construya y firme el HTTP con S3 SigV4. El marcador
vive en el contexto de la solicitud. S3 decide atómicamente si la clave
puede crearse. Los HEAD y GET versionados del publicador ocurren después
del PUT o de un 412, para verificar la versión y el contenido.
[Eventos de boto3](https://docs.aws.amazon.com/boto3/latest/guide/events.html)
[Escrituras condicionales de S3](https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes.html)

La comparación con el modelo de botocore 1.34.131 encontró un único parámetro
no soportado en las llamadas S3 del runtime Silver, el `IfNoneMatch` de
`PutObject` en `pipelines/common/versioned_output.py`. Las llamadas revisadas
de `GetObject`, `HeadObject`, `GetBucketVersioning`, `CopyObject` y
`ListObjectsV2` conservan sus parámetros nativos, incluidos `VersionId`,
`CopySourceIfMatch`, `ExpectedBucketOwner` y el propietario esperado de
la copia. La prueba toma la petición HTTP ya firmada en el límite de
transporte y recalcula la firma con credenciales sintéticas. Comprueba
`If-None-Match: *`, el checksum SHA-256, SSE-S3 AES256, propietario y token.
Simula creación, 412 con bytes iguales y distintos, y propagación de 403.
Verifica la secuencia PUT → HEAD → GET de versión, un único objeto creado,
y que un PUT común queda fuera del adaptador.

Gold `50e7efff79d08a504835934e03cc653a481e5ca4` llama al mismo
`put_manifest` desde `pipelines/gold/distributed_execution.py`.
Su ZIP de wheels contiene psycopg, psycopg-binary y typing-extensions.
Con el SDK nativo, Gold llegaría a un error local de validación al publicar
su manifiesto. La corrección preparada se aplica al cliente Silver.

El Plan real de protección confirmó 0 altas, 4 cambios en sitio y 0 bajas.
El Plan de comprobación con VersionId sintéticos incluyó esos cuatro
cambios y tres cambios de activación en sitio, con 0 altas y 0 bajas.
El Plan definitivo de activación requiere los VersionId reales.
`terraform validate`, `terraform fmt -check -recursive`, Ruff y
`git diff --check` pasaron. Pytest registró 399 pruebas aprobadas y
3 módulos Spark omitidos.

## Recuperación histórica

El segundo intento terminó en TIMEOUT. El procedimiento vigente y el
tercer intento están en [D21.4.17](d21-4-17-silver-timeout.md).

## Recuperación autorizable

Ejecutar desde la raíz del repositorio. Mantener el directorio privado y
usar los tres perfiles STS ya configurados. Cada bloque con Apply, publicación
o inicio requiere su autorización explícita. Si se retoma la recuperación
en otra sesión, cargar el ID guardado y reutilizar los recibos de esta revisión.

### 1. Construir los archivos y revisar el plan de protección

```bash
set -euo pipefail
umask 077
unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN
export AWS_PROFILE=ceiba AWS_REGION=us-east-2 AWS_DEFAULT_REGION=us-east-2 AWS_PAGER=""
export UV_CACHE_DIR="${UV_CACHE_DIR:-${XDG_CACHE_HOME:-$HOME/.cache}/uv}"
prefix=ceiba-retail-lakehouse-dev
owner=$(aws sts get-caller-identity --query Account --output text)
bucket="$prefix-$owner"
root_state="${XDG_STATE_HOME:-$HOME/.local/state}/ceiba/silver"
previous="$root_state/d21.2"
ops_state="$root_state/d21.4.7"
release="$ops_state/release"
work="$ops_state/manifests"
mkdir -p -m 700 "$ops_state" "$work"

ops() {
  PYTHONPATH="$release/a/ceiba_silver_lib.zip" uv run --offline --no-sync python \
    scripts/silver_release_ops.py "$1" --release "$release" --work "$work" "${@:2}"
}
tf() { terraform -chdir=infrastructure "$@"; }
review() {
  tf show -json "$2" | uv run --offline --no-sync python \
    scripts/simulate_silver_iam.py --owner "$owner" --review-recovery "$1"
}

ops build-bootstrap --base-release "$previous/release"
cp "$previous/manifests/"{historical-inventory,bronze-input-references,quarantine-empty}.json "$work/"
cp infrastructure/silver-release.auto.tfvars.json "$ops_state/original.tfvars.json"

if [[ -z "${TF_VAR_budget_alert_email:-}" ]]; then
  read -rs -p 'Correo del presupuesto Terraform existente: ' TF_VAR_budget_alert_email
  printf '\n'
fi
export TF_VAR_budget_alert_email
tf init -input=false -lockfile=readonly
tf plan -input=false -out="$ops_state/protect.tfplan"
review protect "$ops_state/protect.tfplan"
```

Esperar **0 altas, 4 cambios, 0 bajas**. S3 extiende las tres denegaciones
aplicables a los artefactos y cuarentena nuevos y conserva las rutas de la
revisión anterior, sus aprobaciones y manifiestos. Las tres políticas
operativas cambian de revisión. Glue conserva su configuración durante
esta etapa para usar VersionId publicados y verificados al activarlo.

### 2. Aplicar protecciones y publicar con el rol publicador

```bash
# Solo después de aprobar el plan de protección y autorizar su Apply.
tf apply -input=false "$ops_state/protect.tfplan"
```

```bash
# Solo después de autorizar la publicación de esta revisión.
if [[ ! -s "$ops_state/execution-id.txt" ]]; then
  uv run --offline --no-sync python -c 'from uuid import uuid4; print(uuid4().hex)' \
    > "$ops_state/execution-id.txt"
fi
execution_id=$(< "$ops_state/execution-id.txt")
[[ "$execution_id" != dc7c986ed8e94e72bece7864dea1eef7 ]]
ops publish-inputs --authorized-write --profile ceiba-silver-publisher \
  --execution-id "$execution_id" --bucket "$bucket" --owner "$owner" \
  --previous-receipts "$previous/manifests/input-receipts.json"
ops activation --terraform-config "$ops_state/corrected.tfvars.json"
```

El publicador lee y coteja la versión histórica ya publicada. Publica
condicionalmente tres artefactos de la revisión nueva, su cuarentena y la
entrada Silver que referencia esa cuarentena. Usa los controles Bronze de
01 y 02 y guarda todos los VersionId y SHA-256 en el recibo nuevo. Si una
publicación se interrumpe, repetir el comando con el mismo ID y archivos.

### 3. Plan y Apply de activación

```bash
tf plan -input=false -var-file="$ops_state/corrected.tfvars.json" \
  -out="$ops_state/activate.tfplan"
review activate "$ops_state/activate.tfplan"
```

Esperar **0 altas, 3 cambios, 0 bajas**. Se actualizan el job Silver, su
política inline de lectura de artefactos y la política administrada de
lectura de entradas. El job apunta al script y ZIP corregidos y el plan
retira los dos argumentos de instalación de wheels.

```bash
# Solo después de aprobar el plan de activación y autorizar su Apply.
tf apply -input=false "$ops_state/activate.tfplan"
install -m 600 "$ops_state/corrected.tfvars.json" infrastructure/silver-release.auto.tfvars.json
```

Guardar la configuración activa junto al estado de Terraform para que
futuros planes sigan usando la revisión corregida.

### 4. Aprobar, iniciar y verificar un intento nuevo

```bash
aws dynamodb query --table-name "$prefix-silver-control" --consistent-read \
  --key-condition-expression 'pipeline_id = :pipeline' \
  --expression-attribute-values '{":pipeline":{"S":"ceiba-retail"}}' \
  --projection-expression 'record_id,execution_id' --query Items --output json
```

Para el primer intento de recuperación se espera `[]`. Si ya hay un
lease vigente, esperar su liberación o vencimiento. Si aparece `CURRENT`,
reconciliar la publicación antes de aprobar otro intento.

```bash
approver_arn="arn:aws:iam::$owner:role/$prefix-silver-approver"
read -r -p 'Vencimiento aprobado (Unix UTC): ' approval_expires_at
ops draft-approval --profile ceiba-silver-approver \
  --execution-id "$execution_id" --expires-at "$approval_expires_at"
cat "$work/approval-$execution_id.json"
```

```bash
# Solo después de revisar el borrador y autorizar publicar la aprobación nueva.
ops publish-approval --authorized-write --profile ceiba-silver-approver \
  --execution-id "$execution_id" --approver "$approver_arn"
```

```bash
# Solo después de autorizar StartJobRun y el máximo de dos G.1X por 15 minutos.
run_id=$(ops start --authorized-write --profile ceiba-silver-invoker \
  --execution-id "$execution_id")
while true; do
  status=$(aws glue get-job-run --profile ceiba-silver-invoker \
    --job-name "$prefix-silver" --run-id "$run_id" --query JobRun.JobRunState --output text)
  printf '%s %s\n' "$run_id" "$status"
  case "$status" in
    SUCCEEDED) break ;;
    STARTING|RUNNING|WAITING|STOPPING) sleep 15 ;;
    *) exit 1 ;;
  esac
done
ops verify-output --profile ceiba-silver-invoker --execution-id "$execution_id"
```

Si se pierde la respuesta de inicio, recuperar el Job Run ID por su
`execution_id` antes de intentar otra invocación:

```bash
aws glue get-job-runs --profile ceiba-silver-invoker --job-name "$prefix-silver" \
  --query "JobRuns[?Arguments.\"--execution_id\"=='$execution_id'].[Id,JobRunState]" --output table
```

## Repetir únicamente la prueba de compatibilidad

```bash
spark_dir="${XDG_STATE_HOME:-$HOME/.local/state}/ceiba/silver/d21.2/release/spark"
test -d "$spark_dir/pyspark"
sdk_dir=$(mktemp -d)
uv venv --python 3.11 "$sdk_dir"
uv pip install --python "$sdk_dir/bin/python" --no-deps \
  boto3==1.34.131 botocore==1.34.131 s3transfer==0.10.2 jmespath==0.10.0 \
  python-dateutil==2.9.0.post0 six==1.16.0 urllib3==1.25.10
library="$release/a/ceiba_silver_lib.zip"
PYTHONPATH="$library:$spark_dir" "$sdk_dir/bin/python" scripts/check_silver_bootstrap.py --library "$library"
```

La prueba usa transporte simulado. La ejecución administrada
del release corregido y su verificación final quedan pendientes del intento
autorizado.
