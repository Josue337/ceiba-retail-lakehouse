# D22 — Gold, Neon DW y API

## Estado y costo

- Silver terminó en AWS en 1.223 s y 4.892 DPU-s. La lectura transaccional de `CURRENT` y `RUN` confirmó generación 1 y fencing 2. S3 devolvió el manifiesto de la versión fijada con 4.338.243 registros, 17 tablas y 72 archivos. El control Gold estaba vacío y S3 no tenía versiones ni marcadores de borrado bajo `gold/runs/`. El job Glue Gold aún no existe. [Versión y SHA-256 de Silver](../evidence/d22-release.json)
- `ceiba_dw`, PostgreSQL 18.7, usaba 7.790.592 bytes. `dw` pertenece a `neondb_owner` y estaba vacío. `dw_staging` no existe. `ceiba_etl` y `ceiba_api` conectaron con `verify-full` y `channel_binding=require`. Ambos tienen `USAGE` en `dw` y `TEMP` heredado de `PUBLIC`, sin `CREATE` en la base o los esquemas consultados ni membresías o privilegios administrativos. Hay ACL por defecto de tablas y secuencias de `neondb_owner` en `dw`. El servidor reportó 901 conexiones máximas y 3 observadas para la base durante la consulta.
- Versiones `AWSCURRENT` de Gold: HMAC `d3cbd278-7cae-4e22-a4b4-a841efcb969e` y Neon ETL `5d022a22-e47e-40aa-8e49-9ac0b5063879`. El consumidor API usa el secreto separado `neon-dw-api`. `GET /dev/health` devolvió 200 y era el único método desplegado.
- AWS Budgets reportó USD 0,013 acumulados frente al límite mensual de USD 20. Una corrida Gold de 30 minutos con cuatro G.1X consume hasta 2 DPU-h, **USD 0,88** de cómputo. Reservar alrededor de USD 1,00 para la corrida y su uso bajo de S3, DynamoDB, CloudWatch y la prueba API. AWS Budgets puede reflejar el consumo con retraso. [Precio de Glue](https://aws.amazon.com/glue/pricing/)
- El benchmark local previo midió 567,12 MiB persistentes y 93,31 MiB de temporales en el pico muestreado de la carga optimizada. Neon publica 1 GB por proyecto Free, 100 CU-h al mes y 5 GB mensuales de egreso. La capacidad parece viable si la cuota realmente disponible es cercana a ese límite. Verificar plan, consumo y cuota del proyecto en la consola Neon antes de cargar. La medición SQL cubre esta base y el benchmark usa datos sintéticos. Si el cupo efectivo es 0,5 GB, incluso la proyección persistente lo supera. Launch cuesta USD 0,106/CU-h y USD 0,35/GB-mes de almacenamiento, además del historial facturable. Cualquier cambio a un plan pago requiere autorización. [Benchmark del DW](../evidence/full-warehouse-storage-benchmark.json), [planes Neon](https://neon.com/docs/introduction/plans)

## 1. Proteger Gold y preparar el DW

Los cuatro archivos Gold están en `dist/d22/gold/`. Dos compilaciones de
`5243896d00426590eb0222569b1e13cd6102d944` fueron idénticas byte a byte.
El ZIP contiene `pipelines/common/s3_create_only.py` con los bytes de Git.
Las tres ruedas recuperadas localmente coinciden con `uv.lock` y la evidencia
anterior. [Hashes de Gold y Lambda](../evidence/d22-release.json)

El plan real `dist/d22/bootstrap.tfplan` tiene **6 altas IAM, 1 cambio S3,
0 bajas**. Tras autorización de escritura, aplicar este plan para crear los
roles publisher, approver e invoker y proteger los cuatro objetos, la aprobación,
el staging y los recibos. La configuración Silver no requiere intervención.

```bash
umask 077
export AWS_PROFILE=ceiba
export TF_VAR_budget_alert_email
TF_VAR_budget_alert_email=$(python3 -c 'import json; d=json.load(open("infrastructure/terraform.tfstate")); print(next(r for r in d["resources"] if r["type"]=="aws_budgets_budget")["instances"][0]["attributes"]["notification"][0]["subscriber_email_addresses"][0])')
terraform -chdir=infrastructure apply ../dist/d22/bootstrap.tfplan

account=$(aws sts get-caller-identity --query Account --output text)
for role in publisher approver invoker; do
  profile="ceiba-gold-$role"
  aws configure set role_arn "arn:aws:iam::$account:role/ceiba-retail-lakehouse-dev-gold-$role" --profile "$profile"
  aws configure set source_profile ceiba --profile "$profile"
  aws configure set region us-east-2 --profile "$profile"
done
```

El administrador configura el servicio libpq `ceiba_dw_admin` fuera del repo,
con acceso directo a `ceiba_dw` como propietario `neondb_owner`, CA confiable,
TLS `verify-full` y `channel_binding=require`. Tras autorización explícita,
ejecuta lo siguiente, con `--approved-sales-state E` en el comando generador
solo si el equipo autoriza la regla de ventas para producción.

```bash
uv run --offline --no-sync python scripts/d22_warehouse_migration.py > dist/d22/migrate.sql
psql -X "service=ceiba_dw_admin sslmode=verify-full channel_binding=require" \
  -v ON_ERROR_STOP=1 --single-transaction -f dist/d22/migrate.sql
```

El generador extrae `001`, el bootstrap optimizado y `002` a `014` de la
revisión integrada. Elimina únicamente los envoltorios independientes
`BEGIN/COMMIT`, por lo que `psql` ejecuta todo en una transacción. La misma
transacción valida el destino vacío y los privilegios efectivos, revoca
las ACL por defecto obsoletas y conserva `TEMP` solo para ETL entre los
dos consumidores. Una prueba en PostgreSQL 18.6 confirmó la migración y
el rollback completo ante un error forzado al final del archivo. `ceiba_api` puede ejecutar las nueve funciones autorizadas
de `dw` y carece de acceso directo a las tablas y secuencias del modelo.
Si se aprueba `E` después de aplicar el esquema, el administrador registra
esa decisión con `psql -X "service=ceiba_dw_admin sslmode=verify-full channel_binding=require" -v ON_ERROR_STOP=1 -c "INSERT INTO dw.estados_venta_aprobados (estado) VALUES ('E')"`.

## 2. Publicar, activar y ejecutar Gold

Publicar después de la protección S3. El campo `fecha_hora` trae offset `-05`
en las 648.246 facturas históricas y en las 40.419 del lote 01. El campo
`fechaHora` trae `Z` en las 40.210 facturas del lote 02. Se cotejó el SHA-256
del CSV histórico con el manifiesto de extracción y los dos archivos
incrementales con sus manifiestos Landing versionados de S3. Bronze convierte
el campo a `timestamp` con Spark en UTC y conserva el instante indicado por el
offset. Gold debe usar `utc` para derivar la fecha y hora de Bogotá.

La consola reportó 39,84 MB y 0,2 CU-h en Neon Free. La cuota publicada de
1 GB por proyecto (y 20 GB por cuenta) permite una proyección conservadora
de unos 732 MB al sumar el almacenamiento de consola, los 567,12 MiB
persistentes y los 93,31 MiB temporales del benchmark sintético. Quedan
unos 268 MB de margen por proyecto en esa proyección. [Cuotas de Neon](https://neon.com/docs/introduction/plans)

El publicador utiliza los VersionId de secretos de
`dist/d22/preflight.json`. Antes de publicar, el administrador comprueba que
siguen vigentes mediante `describe-secret` sin consultar el contenido.

```bash
set -euo pipefail
export UV_CACHE_DIR=/tmp/ceiba-uv
for entry in "hmac customer-hmac" "warehouse_secret neon-dw"; do
  read -r label secret <<< "$entry"
  expected=$(jq -er --arg label "$label" '.[$label].version_id' dist/d22/preflight.json)
  AWS_PROFILE=ceiba aws secretsmanager describe-secret \
    --secret-id "ceiba-retail-lakehouse/dev/$secret" \
    --query VersionIdsToStages --output json |
    jq -e --arg expected "$expected" \
      'to_entries | map(select(.value | index("AWSCURRENT")) | .key) == [$expected]' >/dev/null
done
AWS_PROFILE=ceiba-gold-publisher uv run --offline --no-sync python -m scripts.d22_gold_ops publish --timestamp-basis utc
terraform -chdir=infrastructure plan -input=false \
  -var-file=../dist/d22/gold.tfvars.json -out=../dist/d22/gold.tfplan
terraform -chdir=infrastructure apply ../dist/d22/gold.tfplan

attempt=dist/d22/attempt-01
AWS_PROFILE=ceiba-gold-approver uv run --offline --no-sync python -m scripts.d22_gold_ops approve --attempt "$attempt"
AWS_PROFILE=ceiba-gold-invoker uv run --offline --no-sync python -m scripts.d22_gold_ops start --attempt "$attempt"
job_run_id=$(jq -er .id "$attempt/job-run.json")
while :; do
  result=$(AWS_PROFILE=ceiba-gold-invoker aws glue get-job-run \
    --job-name ceiba-retail-lakehouse-dev-gold --run-id "$job_run_id" \
    --query 'JobRun.{State:JobRunState,Seconds:ExecutionTime,DPUSeconds:DPUSeconds}' --output json)
  printf '%s\n' "$result"
  state=$(jq -er .State <<< "$result")
  case "$state" in
    STARTING|RUNNING|WAITING|STOPPING) sleep 30 ;;
    *) break ;;
  esac
done
if [ "$state" = SUCCEEDED ]; then
  AWS_PROFILE=ceiba-gold-invoker uv run --offline --no-sync python -m scripts.d22_gold_ops verify --attempt "$attempt"
fi
```

El plan de activación pendiente valida las cuatro versiones **vigentes** de S3,
tamaño y checksum. Debe añadir un job, su rol y política y dos log groups,
sin bajas. El job usa 4 G.1X, 30 min, cero reintentos, concurrencia 1, sin cola ni
Spark UI. El lease es de 3.600 s frente a los 1.800 s de timeout. Los argumentos
protegidos fijan la publicación Silver y ambas versiones de secretos. La
aprobación se guarda una vez, con UUID nuevo, generación esperada 0,
predecesor `null`, identidad derivada del `CURRENT` de Silver y vigencia de una
hora. El invocador verifica la aprobación y ejecuta una sola llamada
`StartJobRun` con reintentos SDK deshabilitados.

La verificación cruza el recibo de PostgreSQL, el objeto S3 por versión y
el `CURRENT/RUN` de DynamoDB antes de activar la API. Si falta respuesta de `StartJobRun`, buscar el UUID
en `get-job-runs`. Si hay un fallo o commit incierto, inspeccionar el puntero
de Neon, S3 y DynamoDB. Para una recuperación autorizada con `CURRENT` ausente,
el job anterior terminal y el lease vencido, repetir `approve` y `start` con
`--recover --attempt dist/d22/attempt-recovery-01`, conservando la misma
identidad y los mismos VersionId. El recibo ya confirmado conserva su UUID
original y se recupera sin reaplicar datos.

## 3. Activar y conciliar la API

Tras confirmar Gold y la regla financiera, regenerar el plan con ambas
configuraciones. La vista previa real `dist/d22/api.tfplan` proponía **2 altas,
3 cambios y 1 baja**, correspondiente al deployment anterior de API Gateway.
El API ID y el stage `dev` se conservan. El ZIP verificado está en
`dist/d22/lambda/backend-lambda.zip`.

```bash
terraform -chdir=infrastructure plan -input=false \
  -var-file=../dist/d22/gold.tfvars.json -var-file=../dist/d22/api.tfvars.json \
  -out=../dist/d22/api-after-gold.tfplan
terraform -chdir=infrastructure apply ../dist/d22/api-after-gold.tfplan

AWS_PROFILE=ceiba uv run --offline --no-sync python -m scripts.d22_check_sales_api
```

El único método analítico expuesto es `GET /dev/sales/summary` con
`AWS_IAM` y HTTPS. Un consumidor dedicado necesita `execute-api:Invoke`
sobre `arn:aws:execute-api:us-east-2:646302429386:y7s7070fsb/dev/GET/sales/summary`.
La prueba usa SigV4, exige 403 sin firma y 200 con firma y compara los cuatro
indicadores contra SQL directo en solo lectura para julio–agosto de 2026.
Los importes y los conteos se comparan sin exponerlos en la salida.
