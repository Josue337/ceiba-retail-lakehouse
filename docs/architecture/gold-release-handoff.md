# Entrega técnica Gold

Revisión del release `50e7efff79d08a504835934e03cc653a481e5ca4`.
El release Silver `75bfc70abfa1c45e57d7e3476b2f865a3ac5578a` permanece vigente.
Gold se entrega para revisión local con ambos jobs deshabilitados.

| Artefacto | Bytes | SHA-256 |
| --- | ---: | --- |
| `ceiba_gold_job.py` | 139 | `69d99f05c510677bdd64ffe8d16798b1e6b435ee2b166badb59c173fa5b57a09` |
| `ceiba_gold_lib.zip` | 99.234 | `16ff7bddfbd7f30b0ae616518003ccd874b1fedff9c262a62f0f8fcc3a7426ea` |
| `ceiba_gold.gluewheels.zip` | 4.209.588 | `7529c152fc4a7031f6482674bb7191f0293ca72f258e16409916a0cfc8768646` |
| `release.json` | 1.084 | `d172bfe3f4e276226d38633fd08e889252205e661bca6096a8c99f1e110e4f1f` |

[Evidencia estructurada y hashes de los wheels](../evidence/gold-release.json).

## Invocación y permisos

El iniciador envía `--execution_id`, `--input_manifest_key`,
`--input_manifest_version_id`, `--input_manifest_sha256`,
`--approval_version_id` y `--approval_sha256`. Glue aporta `--JOB_NAME`.
Terraform protege los argumentos del bucket, dueño, revisión, control
propio y `--silver_control_table`. También protege `--hmac_secret_id`,
`--hmac_secret_version_id`, `--warehouse_secret_id`,
`--warehouse_secret_version_id`, `--timestamp_basis`, script, biblioteca,
temporales y `--additional-python-modules` con `--no-index`. En
`phase2_glue_jobs.gold` se fijan ambas versiones de secreto, base temporal,
`artifact_approval` y `wheels_approval`. El bundle de dependencias debe
ubicarse junto al script con su nombre exacto. Glue 5.0 admite ZIP de
wheels en esa opción. [Dependencias Python para Glue](https://docs.aws.amazon.com/glue/latest/dg/aws-glue-programming-python-libraries.html)

La aprobación se lee por versión y SHA-256 de
`manifests/gold-approvals/<revisión>/<execution_id>.json`. La escribe un
principal independiente con permiso de aprobación. Campos exactos:

- `schema_version` igual a `1.0.0`, `stage` igual a
  `gold-release-approval`, `job_name`, `execution_id`,
  `silver_control_table`, `etl_control_table` y `expires_at` entero Unix UTC.
- `identity` igual al resultado de `build_identity` con el manifiesto Silver
  exacto, la revisión Gold, la generación y huella predecesoras, el ARN y
  VersionId HMAC, la base temporal y el modelo `optimized-v1`. Bootstrap
  requiere generación 0 y predecesor JSON `null`.
- `warehouse_secret` con `id` y `version_id` exactos del secreto ETL.
  El contenido del secreto queda en Secrets Manager.

Gold coteja `CURRENT` y `RUN` de Silver, manifiesto, huella y objetos
versionados. La materialización derivada usa
`artifacts/temp/gold/execution_id=<id>/`; los recibos se escriben en
`gold/runs/execution_id=<id>/`. Los roles quedan limitados así:

| Recurso | Alcance |
| --- | --- |
| Control Silver | Lectura de `ceiba-retail-lakehouse-dev-silver-control`, partición `ceiba-retail` |
| Control Gold | Lectura y escritura transaccionales en `ceiba-retail-lakehouse-dev-gold-control`, partición `ceiba-retail-gold` |
| S3 | Lectura de versiones Silver y aprobaciones Gold; trabajo en los prefijos Gold existentes; lectura de los tres artefactos exactos |
| Secrets Manager | Solo VersionId protegidos de HMAC y Neon DW ETL para Gold. El secreto API no se concede al job. |
| PostgreSQL | Conexión TLS `verify-full`, `channel_binding=require` y CA del sistema AL2023. Rol `ceiba_etl`. |

Josué debe verificar las versiones y SHA-256 vigentes de las tres claves
que cargará Glue, protegerlas frente a sobrescritura, mantener permisos
efectivos acotados, validar que staging sea inmutable durante Spark y
comprobar conectividad y CA desde el runtime. Una versión de credenciales
puede rotar con aprobación nueva dentro del mismo destino. Un cambio de
destino o de clave HMAC requiere una transición de datos revisada.

## PostgreSQL y API

Para un DW nuevo, el administrador crea `ceiba_etl` y `ceiba_api`, aplica
`001`, ejecuta `sql/bootstrap/optimized_storage.sql` con las tablas vacías y
aplica `002` a `014` en orden. `013` registra el puntero y el recibo de
recuperación. `014` concede a ETL lectura de las plantillas, uso de tablas
temporales, lectura/inserción/actualización del modelo y puntero, e inserción
en la auditoría. `ceiba_api` recibe solo ejecución de las nueve funciones
analíticas del esquema. Para un DW poblado se requiere revisión de esquema,
pertenencia a roles, privilegios heredados y migración del puntero antes
del piloto.

El cargador reusa una tabla temporal por vez, conserva claves sustitutas y
decimales, rechaza claves omitidas y versiones antiguas, y confirma datos,
puntero y recibo juntos en PostgreSQL. DynamoDB se completa después del
commit. Si falla el recibo, el reintento autorizado para la misma identidad
usa el recibo del intento original sin volver a escribir las tablas. Ante
resultado incierto, se conserva el lease hasta su expiración. La prueba
física usó PostgreSQL real y DynamoDB simulado.

Los proxies Next conservan `/dev` y los parámetros de consulta. Pasaron
27 combinaciones de las nueve rutas con o sin etapa y barra final. Esta
corrección no cambia el diseño. Los métodos analíticos de API Gateway
conservan `AWS_IAM`; consumirlos remotamente requiere un cliente
autorizado con SigV4. La prueba de rutas usa el handler local, sin tráfico
contra la API publicada.

## Reproducción y límites

Con las tres ruedas exactas de `uv.lock` en un directorio local
`wheelhouse` (las URLs están en el lockfile y los hashes en la evidencia):

```bash
export UV_CACHE_DIR=/tmp/ceiba-uv
revision=50e7efff79d08a504835934e03cc653a481e5ca4
output=$(mktemp -d /tmp/ceiba-gold-release.XXXXXX)
wheelhouse=/tmp/ceiba-gold-wheelhouse
for build in a b; do
  uv run --offline --no-sync python scripts/build_gold_release.py \
    --revision "$revision" --wheelhouse "$wheelhouse" --output-dir "$output/$build"
done
diff -qr "$output/a" "$output/b"
sha256sum "$output/a/"*
python3 -m zipfile -e "$output/a/ceiba_gold.gluewheels.zip" "$output/wheels"
uv pip install --offline --no-index --target "$output/native" "$output/wheels/"*.whl
PYTHONPATH="$output/native" PSYCOPG_IMPL=binary uv run --offline --no-sync \
  python -c 'import psycopg; print(psycopg.__version__, psycopg.pq.__impl__, psycopg.pq.version())'
node frontend/tests/api-stage.test.cjs
```

Para repetir el rollback, usar un clúster PostgreSQL local desechable con
`ceiba_api` y `ceiba_etl` sin privilegios de administrador. El DSN debe
indicar explícitamente un socket Unix o loopback y permitir crear una base
aislada. El test crea su propia base. Las migraciones se aplican a esa base.

```bash
export CEIBA_TEST_POSTGRES_DSN='host=/ruta/al/socket/aislado dbname=postgres user=ceiba_admin'
export TZ=UTC
PYTHONPATH="$output/native" PSYCOPG_IMPL=binary uv run --offline --no-sync \
  pytest -q tests/integration/test_gold_rollback.py
```

Aprobaron 768 pruebas del host, con 13 omisiones. El rollback físico
adicional aprobó en 1,07 s con PostgreSQL 17.5 y los wheels exactos. Ruff,
validación Terraform y siete planes con proveedor simulado aprobaron.
Se conserva el aviso previo del diagnóstico EMRFS.

El operador confirmó la instalación y la importación desde los wheels
del release en la imagen local Glue 5.0, con red deshabilitada, 5 GB
de memoria y 4 CPU. Salida confirmada:

```text
Successfully installed psycopg-3.3.9 psycopg-binary-3.3.9 typing-extensions-4.16.0
3.3.9 binary 180006
```

La comprobación cubre las dependencias nativas en el contenedor. El
piloto sigue sujeto a la aprobación versionada, las referencias oficiales,
la configuración financiera, los permisos y TLS efectivos, y la medición
del consumo en Neon. Sin cambios remotos.
