# D21.4.17 · Integración Silver y Gold y recuperación del TIMEOUT

## Evidencia e identidad del intento

| Campo | Valor |
|---|---|
| Execution ID | `dbc9bc6d85964b17bc4195d03cc6aac4` |
| Glue Job Run ID | `jr_fc8839dde8832c6cef15a9cc4c6992d39dbd357710bd3b7631cbc5367a24f6a8` |
| Resultado Glue | `TIMEOUT`, 900 segundos, 1801 DPU-seconds |
| Fingerprint anterior | `825a1b408ea07fd23e3a6eefb29bd441861628009bef0f7278352faf7307350e` |
| Control leído en AWS a las 07:39:14 UTC del 2 de diciembre de 2026 | `LOCK` propietario del segundo intento, fencing 1. `RUN` en `IN_PROGRESS`, intento 1 y generación esperada 0. `CURRENT` ausente. |
| Vencimiento registrado | `1796197551`, 07:45:51 UTC / 02:45:51 en Bogotá |
| Staging del segundo intento | 61 objetos, 430483588 bytes, 61 versiones y 0 marcadores de borrado |
| Salida del segundo intento | 0 objetos, 0 versiones y 0 manifiestos |

`inspect-timeout` comprueba el run terminal y lee `LOCK`, `CURRENT` y el
`RUN` anterior en una transacción. También cuenta las versiones de staging
y salida. El código aborta la preparación de la aprobación, su publicación
y la invocación si el lease sigue vigente, cambió su propietario o fencing,
o existe `CURRENT`. Si aparece una publicación, reconciliar el manifiesto
por su versión y digest antes de decidir el siguiente paso.

El claim normal tras el vencimiento crea un `RUN` con el fingerprint nuevo,
intento 1 y fencing 2. La revisión y el manifiesto versionado forman parte
del fingerprint. La aprobación se liga además al ID de ejecución nuevo y al
bootstrap de generación 0. Tras publicar, `verify-output` comprueba generación
1, el manifiesto versionado del nuevo propietario y la liberación del LOCK
con fencing 2. Mantener el staging y los registros históricos como evidencia.

El lease dura 3600 segundos desde cada claim o renew. Silver renueva tras
materializar el histórico, al comenzar cada escritura de tabla y antes de
publicar el manifiesto. La preparación y validación Spark carecen de
heartbeat periódico. Con 1800 segundos de timeout Glue hay 1800 segundos de
margen sobre un lease nuevo, aun si la fase más larga abarca toda la
ejecución. Un timeout forzoso puede interrumpir `fail` y la salida del
`ExitStack`. El vencimiento y el fencing permiten recuperar ese caso.

## Integración y registro reproducible

El ZIP definitivo tiene SHA-256
`21d6f718ad8a84da50c3c14d23c5b634d9b0d4cc39ffdedc4c4934264a7a939e`.
Se verificaron los 11 archivos de su manifiesto y los 40 registros de los
dos ZIP históricos. La base Git es
`5062eb911ae092bd7a1187c97ba6e7a2d892bed3`. Los dos parches se comprobaron
y aplicaron en un worktree separado, en el orden de la entrega. El parche
Parquet experimental permanece en el ZIP de evidencia. La revisión provisional
`80c90428241eb146f3c797a2d08875240d6957e4` identifica los artefactos del segundo
intento y se conserva junto con `75bfc70abfa1c45e57d7e3476b2f865a3ac5578a`
en las protecciones S3.

El runtime usa `pipelines/common/s3_create_only.py` para ambos jobs. La
compatibilidad se instala una sola vez por cliente creado con un modelo sin
`IfNoneMatch`. El SDK firma la condición con SigV4 junto con SHA-256, SSE-S3 y
propietario esperado. El escritor reintenta conflictos condicionales 409
hasta tres PUT y verifica por versión y digest cualquier reutilización
tras un 412. Spark retiene `family_issues` y `selected_reconciliation`
en `MEMORY_AND_DISK`. Los callbacks de limpieza se registran antes de
persistir y se ejecutan en orden inverso. Un fallo de limpieza se registra
sin detalles del DataFrame y los demás callbacks se ejecutan.

Tras autorizar **los commits**, ejecutar en `feat/activate-silver` desde la
raíz. El índice debe estar vacío al comenzar. Los commits existentes de Juan
ya forman parte de la base. Estos comandos preservan la autoría de sus dos
parches y registran aparte la reconciliación local.

```bash
set -euo pipefail
git diff --cached --quiet
base=5062eb911ae092bd7a1187c97ba6e7a2d892bed3
test "$(git rev-parse HEAD)" = "$base"
bundle="${XDG_STATE_HOME:-$HOME/.local/state}/ceiba/integration/definitive"
juan=$(git show -s --format='%an <%ae>' "$base")

git apply --cached --check "$bundle/patches/01-s3-compatibility.patch"
git apply --cached "$bundle/patches/01-s3-compatibility.patch"
git diff --cached --check
git commit --author "$juan" -m "fix(etl): share conditional S3 writes across Silver and Gold"
git apply --cached --check "$bundle/patches/02-silver-family-persistence.patch"
git apply --cached "$bundle/patches/02-silver-family-persistence.patch"
git diff --cached --check
git commit --author "$juan" -m "perf(silver): persist the two shared invoice family relations"

git add -- .gitignore PROJECT_STATUS.md \
  docs/architecture/d21-2-silver-deployment.md \
  docs/architecture/d21-4-7-silver-bootstrap.md \
  docs/architecture/d21-4-17-silver-timeout.md docs/evidence/silver-bootstrap-release.json \
  infrastructure/{locals,main,silver-gold-iam,silver-operations,variables}.tf \
  infrastructure/silver-operations.auto.tfvars infrastructure/modules/glue/phase2.tf \
  infrastructure/modules/storage/{main,variables}.tf infrastructure/tests/silver-gold.tftest.hcl \
  pipelines/silver/distributed_execution.py \
  scripts/{build_gold_release,build_silver_release,check_silver_bootstrap,silver_release_ops,simulate_silver_iam}.py \
  scripts/silver_bootstrap.patch tests/unit/{test_bronze_incremental_iam,test_silver_glue_job}.py
git diff --cached --check
git diff --cached --stat
git commit -m "feat(silver): prepare fenced recovery with Glue Spark event logs"
```

Guardar `infrastructure/silver-release.auto.tfvars.json` localmente junto
con el estado. Contiene las referencias de la revisión activa.

## Validación de la intervención

| Comprobación | Resultado |
|---|---|
| Python 3.11 con uv, Ruff y Git | 787 pruebas aprobadas y 14 omitidas en la suite base. Ruff y `git diff --check` aprobaron. |
| PySpark 3.5.4 local | 122 pruebas de Silver, 3 de Gold dimensional y 9 de normalización monetaria aprobadas. Se comprobó persistencia y liberación de dos DataFrames reales al salir por excepción. La prueba Gold usó `TZ=UTC` para que los datetimes del fixture representaran UTC. |
| SDK 1.44.14 y 1.34.131 | 3 escenarios combinados y 95 pruebas focalizadas aprobadas en cada SDK. El transporte HTTP de AWS y las transacciones fueron simulados. |
| Terraform | Formato y validación aprobados. 13 planes con proveedor simulado aprobados, incluidos la protección, el rechazo de activación sin hashes y el alcance de eventos Spark. |
| Empaquetado | Dos empaquetados de prueba idénticos por job con el módulo compartido. La prueba usó un árbol Git temporal para el contenido de los ZIP. El builder oficial requiere el commit integrado. |
| Prueba histórica de bootstrap | Modelo de Glue y verificación SigV4 aprobados con su SDK 1.34.131 y el PySpark local. |

La suite base omitió módulos Spark, dos casos de caché y dos pruebas que
necesitan un servidor PostgreSQL de prueba. Silver, Gold dimensional, caché
y normalización se probaron aparte. El entorno dispone del cliente PostgreSQL,
pero falta un servidor local para rollback e integración física. La sesión
AWS expiró antes de la relectura posterior al vencimiento, la simulación AWS
de IAM y el plan real. El primer run de recuperación requiere comprobar en
Glue la escritura de eventos Spark, el tiempo de ejecución, el uso de memoria
y spill, y la salida verificada para volumen oficial.

## Archivos de la reconciliación

| Área | Archivos |
|---|---|
| Publicación S3 | `pipelines/common/s3_create_only.py`, `pipelines/common/versioned_output.py`, los entrypoints `pipelines/{silver,gold}/glue_job.py` y sus pruebas de SDK/publicación |
| Calidad y persistencia Silver | `pipelines/silver/{consolidation,distributed_execution,final_families,pipeline}.py` y la prueba de limpieza en `tests/unit/test_silver_glue_job.py` |
| Glue, IAM y S3 | `infrastructure/{locals,main,silver-gold-iam,silver-operations,variables}.tf`, `modules/glue/phase2.tf`, el módulo `storage` y `tests/silver-gold.tftest.hcl` |
| Operación y evidencia | Builders Silver y Gold, `scripts/silver_release_ops.py`, `scripts/simulate_silver_iam.py`, la prueba histórica de bootstrap, `PROJECT_STATUS.md` y los procedimientos Silver |

## Preparar el release y el plan de protección

Usar la sesión vigente del perfil `ceiba` en `us-east-2`. Si AWS devuelve
`ExpiredToken`, renovar la sesión con `aws login --profile ceiba` y repetir
la comprobación. Las lecturas de control y los planes se ejecutan antes de
solicitar autorización de escritura. Mantener el estado y los planes en
directorios privados. Ejecutar desde la raíz.

```bash
set -euo pipefail
umask 077
unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN
export AWS_PROFILE=ceiba AWS_REGION=us-east-2 AWS_DEFAULT_REGION=us-east-2 AWS_PAGER=""
repo=$PWD
prefix=ceiba-retail-lakehouse-dev
owner=$(aws sts get-caller-identity --query Account --output text)
bucket="$prefix-$owner"
previous="${XDG_STATE_HOME:-$HOME/.local/state}/ceiba/silver/d21.4.7"
ops_state="${XDG_STATE_HOME:-$HOME/.local/state}/ceiba/silver/d21.4.17"
release="$ops_state/release"
work="$ops_state/manifests"
mkdir -p -m 700 "$release" "$work"
revision=$(git rev-parse --verify HEAD^{commit})
printf '%s\n' "$revision" > "$ops_state/revision.txt"

tf() { terraform -chdir=infrastructure "$@"; }
ops() {
  PYTHONPATH="$release/a/ceiba_silver_lib.zip:$repo" uv run --offline --no-sync python \
    scripts/silver_release_ops.py "$1" --revision "$revision" --release "$release" --work "$work" "${@:2}"
}
read_timeout() {
  PYTHONPATH="$repo" uv run --offline --no-sync python scripts/silver_release_ops.py \
    inspect-timeout --profile ceiba --bucket "$bucket" --owner "$owner"
}
review() {
  tf show -json "$2" | PYTHONPATH="$repo" uv run --offline --no-sync python \
    scripts/simulate_silver_iam.py --owner "$owner" --revision "$revision" --review-recovery "$1"
}

PYTHONPATH="$repo" uv run --offline --no-sync python scripts/silver_release_ops.py \
  protect --revision "$revision" --terraform-config "$ops_state/protect.tfvars.json"
uv run --offline --no-sync python scripts/build_silver_release.py --revision "$revision" --output-dir "$release/a"
uv run --offline --no-sync python scripts/build_silver_release.py --revision "$revision" --output-dir "$release/b"
for file in ceiba_silver_job.py ceiba_silver_lib.zip release.json; do
  cmp "$release/a/$file" "$release/b/$file"
done
(cd "$release/a" && sha256sum ceiba_silver_job.py ceiba_silver_lib.zip release.json > "$release/SHA256SUMS")
(cd "$release/a" && sha256sum -c "$release/SHA256SUMS")
unzip -Z1 "$release/a/ceiba_silver_lib.zip" | grep -Fx pipelines/common/s3_create_only.py

for file in historical-inventory bronze-input-references quarantine-empty; do
  install -m 600 "$previous/manifests/$file.json" "$work/$file.json"
done
install -m 600 "$work/quarantine-empty.json" "$release/quarantine-empty.json"

if [[ -z "${TF_VAR_budget_alert_email:-}" ]]; then
  read -rs -p 'Correo del presupuesto Terraform existente: ' TF_VAR_budget_alert_email
  printf '\n'
fi
export TF_VAR_budget_alert_email
read_timeout
tf init -input=false -lockfile=readonly
tf plan -input=false -var-file="$ops_state/protect.tfvars.json" -out="$ops_state/protect.tfplan"
review protect "$ops_state/protect.tfplan"
```

El plan de protección debe tener cuatro cambios en sitio. La política del
bucket añade los artefactos y la cuarentena de la revisión nueva a las tres
denegaciones existentes. Las políticas de los tres roles operativos pasan a
la nueva revisión. El job sigue apuntando a la revisión provisional. Si se
retoma la sesión, cargar `revision=$(< "$ops_state/revision.txt")` y
comprobar `sha256sum -c` desde `"$release/a"` antes de continuar.

## Publicar y revisar la activación

Ejecutar los bloques de Apply, publicación e invocación únicamente con la
autorización correspondiente. Usar los perfiles temporales separados de
publicador, aprobador e invocador.

```bash
tf apply -input=false "$ops_state/protect.tfplan"
install -m 600 "$ops_state/protect.tfvars.json" infrastructure/silver-candidate.auto.tfvars.json
```

```bash
if [[ ! -s "$ops_state/execution-id.txt" ]]; then
  uv run --offline --no-sync python -c 'from uuid import uuid4; print(uuid4().hex)' > "$ops_state/execution-id.txt"
fi
execution_id=$(< "$ops_state/execution-id.txt")
ops publish-inputs --authorized-write --profile ceiba-silver-publisher \
  --execution-id "$execution_id" --bucket "$bucket" --owner "$owner" \
  --previous-receipts "$previous/manifests/input-receipts.json"
ops activation --execution-id "$execution_id" --terraform-config "$ops_state/activate.tfvars.json"
tf plan -input=false -var-file="$ops_state/protect.tfvars.json" \
  -var-file="$ops_state/activate.tfvars.json" -out="$ops_state/activate.tfplan"
review activate "$ops_state/activate.tfplan"
```

Esperar tres cambios en sitio en el job Silver, su política de ejecución y la
política administrada de entradas versionadas. Los artefactos e inputs
requieren recibos de publicación S3 con VersionId y SHA-256 reales. Glue
carga por URI y el operador coteja que las versiones actuales coincidan con
los recibos. Las protecciones de creación única y de borrado impiden cambiar
esas rutas entre la verificación y el arranque. El job usa Glue 5.0, SDK
nativo, 4 G.1X, timeout de 30 minutos, cero reintentos y una ejecución
concurrente como máximo, sin cola. Los eventos Spark se escriben en
`artifacts/spark-events/silver/<revisión>/` con permisos de objetos y listado
limitados al prefijo, acceso público bloqueado, TLS y SSE-S3 por defecto. Usar
la UI con acceso autorizado a esos logs. Techo de cómputo del run
aproximadamente 2 DPU-horas, sujeto a precios y consumo vigentes.

[AWS Glue Spark UI](https://docs.aws.amazon.com/glue/latest/dg/monitor-spark-ui-jobs.html)

```bash
tf apply -input=false "$ops_state/activate.tfplan"
install -m 600 "$ops_state/activate.tfvars.json" infrastructure/silver-release.auto.tfvars.json
```

Conservar ambos archivos de variables activos para planes futuros.

## Aprobar, invocar y verificar el tercer intento

```bash
read_timeout
execution_id=$(< "$ops_state/execution-id.txt")
approver_arn="arn:aws:iam::$owner:role/$prefix-silver-approver"
read -r -p 'Vencimiento aprobado (Unix UTC): ' approval_expires_at
ops draft-approval --profile ceiba-silver-approver \
  --execution-id "$execution_id" --expires-at "$approval_expires_at"
```

Revisar el archivo `approval-$execution_id.json` en `$work`. Tras autorizar
la publicación de esa aprobación y, por separado, la invocación del job:

```bash
ops publish-approval --authorized-write --profile ceiba-silver-approver \
  --execution-id "$execution_id" --approver "$approver_arn"
run_id=$(ops start --authorized-write --profile ceiba-silver-invoker --execution-id "$execution_id")
while true; do
  status=$(aws glue get-job-run --profile ceiba-silver-invoker --job-name "$prefix-silver" \
      --run-id "$run_id" --query JobRun.JobRunState --output text)
  printf '%s %s\n' "$run_id" "$status"
  case "$status" in
    SUCCEEDED) break ;;
    STARTING|RUNNING|WAITING|STOPPING) sleep 15 ;;
    *) exit 1 ;;
  esac
done
ops verify-output --profile ceiba-silver-invoker --execution-id "$execution_id"
```

Si se pierde la respuesta de inicio, buscar el run por `execution_id` antes
de cualquier otra invocación. Registrar el recibo local mediante el ID recuperado.

```bash
run_id=$(aws glue get-job-runs --profile ceiba-silver-invoker --job-name "$prefix-silver" \
  --query "JobRuns[?Arguments.\"--execution_id\"=='$execution_id'].Id | [0]" --output text)
[[ "$run_id" =~ ^jr_[0-9a-f]{64}$ ]]
receipt="$work/glue-run-$execution_id.json"
if [[ ! -e "$receipt" ]]; then
  (set -o noclobber; printf '{"job_run_id":"%s"}\n' "$run_id" > "$receipt")
fi
```

## Preparar Gold con el mismo commit

Usar el wheelhouse revisado para CPython 3.11 x86_64. El builder verifica los
wheels contra `uv.lock`. Construir y cotejar localmente. La operación Gold
continúa con el manifiesto comprometido de Silver, el recibo de aprobación
Gold y el procedimiento independiente de Neon DW.

```bash
: "${wheelhouse:?Ruta absoluta del wheelhouse Gold aprobado}"
gold="$ops_state/gold"
mkdir -p -m 700 "$gold"
for build in a b; do
  uv run --offline --no-sync python scripts/build_gold_release.py \
    --revision "$revision" --wheelhouse "$wheelhouse" --output-dir "$gold/$build"
done
for file in ceiba_gold_job.py ceiba_gold_lib.zip ceiba_gold.gluewheels.zip release.json; do
  cmp "$gold/a/$file" "$gold/b/$file"
done
(cd "$gold/a" && sha256sum ceiba_gold_job.py ceiba_gold_lib.zip ceiba_gold.gluewheels.zip release.json > "$gold/SHA256SUMS")
(cd "$gold/a" && sha256sum -c "$gold/SHA256SUMS")
unzip -Z1 "$gold/a/ceiba_gold_lib.zip" | grep -Fx pipelines/common/s3_create_only.py
```

[Entrega Gold y procedimiento Neon DW](gold-release-handoff.md)
