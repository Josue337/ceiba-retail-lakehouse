# Entrega técnica de Silver a Josué

## Estado y alcance

El invocador Glue 5.0 está implementado para `us-east-2`. El job permanece sin
activar. El piloto admite histórico, lote 01 y lote 02 y exige autorización
versionada con cero exclusiones. La aprobación efectiva, los VersionId
oficiales y la validación IAM siguen a cargo de los responsables de la entrega.

La [corrida física local](../evidence/phase2-physical-integration.json)
confirma el adaptador local de Silver a PostgreSQL y el handler. La ruta
distribuida y el invocador se comprobaron mediante pruebas focalizadas
sin AWS. Aprobaron 220 pruebas agrupadas, incluidas 101 pruebas focalizadas de Silver. La corrida física anterior no se repitió
porque los cambios afectan el adaptador distribuido.

Release exacto: `75bfc70abfa1c45e57d7e3476b2f865a3ac5578a`.

| Archivo | Bytes | SHA-256 |
| --- | ---: | --- |
| `ceiba_silver_job.py` | 141 | `9eee51373b913c3702ce1cd3f231e4a756562f7c6ac524c74c84c79257499101` |
| `ceiba_silver_lib.zip` | 77697 | `6e1130f176ce0c8351a9137ceae21b0dc294c208950ebee6f9acb486c05292f2` |
| `release.json` | 382 | `46daab7c9c5adc1ea9c68d56760fec655b3b811b21b461b8ac45023999f32f76` |
| `quarantine-empty.json` | 78 | `d33ae7792c2f00b6a4f3c2e994a4871269404bd72d71f5ae11b504580f6e1f79` |

[Registro del release](../evidence/silver-release.json) y [documento vacío para revisión](../evidence/silver-quarantine-empty.json).

## Contratos previos al piloto

1. **Histórico.** Publicar un JSON bajo
   `bronze/manifests/historical/<archivo>.json`. Debe contener
   `schema_version=1.0.0`, `stage=bronze-historical-inventory`,
   `contract_sha256` canónico del contrato Landing y `sources` con las 17
   fuentes. Cada fuente contiene `rows` según contrato y `objects` con
   `key`, `version_id`, `size_bytes` y `etag` con comillas. Las rutas son
   Parquet directos bajo `bronze/fuente=<fuente>/lote=<historical o catalogs>/`.
   Se valida cardinalidad, duplicados y coincidencia de versiones. El hash del
   contrato se deriva del JSON canónico, no del archivo con espacios.
2. **Autorización de cuarentena vacía.** Guardar el archivo reproducible que se
   genera abajo. El revisor aprueba su versión exacta bajo
   `manifests/authorizations/`. Una lista vacía no aprueba conflictos de
   datos: el job se detiene ante cualquier exclusión detectada.
3. **Manifiesto de entrada** en `manifests/silver-input/`. Campos exactos
   `schema_version=1.0.0`, `stage=silver-input`, `sources` y
   `quarantine_authorization`. `sources` tiene las claves `historical`, `01`
   y `02`, cada una con `manifest_key`, `manifest_version_id`,
   `manifest_sha256`. Los dos incrementales deben apuntar a
   `bronze/incremental/lote=<01 o 02>/runs/<32 hex>/_published.json` y coincidir
   con los registros Bronze `PUBLISHED`. `quarantine_authorization` contiene
   `key`, `version_id` y `sha256` del documento vacío.
4. **Aprobación de ejecución**, escrita por un principal de aprobación
   separado de los iniciadores y ejecutores. Ruta
   `manifests/silver-approvals/<commit completo>/<execution_id>.json`.
   Campos exactos `schema_version=1.0.0`, `stage=silver-release-approval`,
   `job_name`, `execution_id`, `bronze_control_table`, `etl_control_table`,
   `identity` y `expires_at` entero Unix UTC. `identity` es el objeto exacto
   producido por `build_identity(config, expected_generation=...,
   expected_predecessor=...)`: incluye contrato, etapa, bucket, propietario,
   tupla exacta del manifiesto, commit y predecesor. Para bootstrap son
   generación `0` y predecesor JSON `null`. Para avanzar se usa la
   generación y la huella de `CURRENT`. La transacción vuelve a verificar el
   predecesor. El parámetro de ejecución debe aprobarse de nuevo con ID nuevo
   si un intento fallido requiere reintento.
5. **Salida.** El job emite `silver/runs/execution_id=<id>/_published.json`
   con versión de esquema, huella, identidad, generación, conteos, esquema e
   inventario Parquet versionado, auditoría de cuarentena y referencias
   exactas de aprobación y fuentes. Solo se consume el manifiesto con
   `CURRENT` y `RUN` publicados en el control. El ID del run identifica
   también al propietario del lease y a los prefijos del intento.

## Argumentos y controles de Glue

| Parámetros | Procedencia |
| --- | --- |
| `--JOB_NAME` | Nombre efectivo del job Glue |
| `--bucket`, `--bucket_owner`, `--etl_control_table`, `--bronze_control_table`, `--historical_inventory_key`, `--artifact_revision` | Valores fijos del job, protegidos en `NonOverridableArguments` |
| `--execution_id` | 32 hex minúsculas, aprobado para este intento |
| `--input_manifest_key`, `--input_manifest_version_id`, `--input_manifest_sha256` | Referencia exacta aprobada del manifiesto Silver |
| `--approval_version_id`, `--approval_sha256` | Versión exacta y SHA-256 de la aprobación de ese ID |
| `--extra-py-files`, `--TempDir`, `--job-bookmark-option` | Valores protegidos del job. Fijar la biblioteca y la ruta temporal, y desactivar bookmarks. |

Fijar también `Command.ScriptLocation` a la ruta del release, cualquier
opción de entorno capaz de sustituir código y el rol de ejecución. El
lanzador comprueba el commit incorporado. La revisión debe comprobar los
hashes de los dos objetos que Glue cargará y proteger las claves contra
nuevas versiones o borrado, porque Glue carga por ruta. Limitar
`glue:StartJobRun` al principal invocador aprobado y al job Silver. Ese
principal debe pasar únicamente los seis parámetros por ejecución de la
tabla. Revisar la configuración efectiva de Glue y mantener un máximo de
un run concurrente, sin reintentos automáticos. [Precedencia de argumentos y configuración Glue](https://docs.aws.amazon.com/glue/latest/dg/aws-glue-programming-etl-glue-arguments.html)

## Matriz IAM para revisión

| Recurso | Permisos requeridos o por probar |
| --- | --- |
| Artefactos de la revisión | Lectura `s3:GetObject` en script y ZIP exactos. Verificar versiones y SHA-256 con el principal de entrega. Conservar las claves publicadas sin sobrescrituras. |
| Manifiestos y aprobaciones | `s3:GetObjectVersion` en las claves/versiones admitidas. El job tiene lectura. Solo el principal aprobador tiene escritura en `manifests/silver-approvals/`. Proteger versiones de borrado y limitar su vigencia. |
| Bronze histórico e incremental | `s3:GetObjectVersion` para lectura/copia exacta. En incremental, `s3:GetObject` para HEAD de la versión vigente y `s3:ListBucket` por prefijo para comprobar inventario. Limitar el alcance a histórico, catálogos, 01 y 02. |
| Bucket | `s3:GetBucketVersioning`. Validar si el conector Spark requiere `s3:GetBucketLocation`. `s3:ListBucket` con condiciones de prefijo para los inventarios y los probes necesarios. |
| Materialización y salida Silver | `s3:PutObject` en staging y runs de Silver, `s3:GetObject` y `s3:GetObjectVersion` para leer y verificar. Comprobar en el committer si necesita operaciones multipart o borrado de objetos temporales no publicados. Proteger manifiestos y Parquet publicados contra modificación y eliminación. |
| DynamoDB Bronze | `dynamodb:GetItem` con lectura consistente en la tabla Bronze de clave `(batch_id, stage)`. Limitar `LeadingKeys` a `lote_01` y `lote_02`. |
| DynamoDB Silver | Tabla separada con claves String `(pipeline_id, record_id)`. `dynamodb:GetItem`, `dynamodb:PutItem` y `dynamodb:ConditionCheckItem` para transacciones. Restringir `LeadingKeys` a `ceiba-retail` y verificar `EnclosingOperation` en las acciones que lo admiten. |
| CloudWatch Logs | Dar al job únicamente escritura sobre destinos de logs aprobados. Revisar `logs:CreateLogStream` y `logs:PutLogEvents`, y creación de grupo solo si corresponde. |

La comprobación de inventario antes y después de Spark no garantiza
inmutabilidad durante lecturas perezosas. Acreditar dicha garantía para
staging antes de activar. El job Silver no solicita secretos ni escribe
controles Bronze. Separar los roles de aprobación, de gestión del job y de
lanzamiento. Probar permisos efectivos con el committer de Glue 5.0 y revisar
el límite de 5.000.000.000 bytes por copia. [IAM de transacciones DynamoDB](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/transaction-apis-iam.html)

## Revisión tras integrar main

El merge `a0440c2` incorpora PR #16 y PR #17, con las evidencias de Bronze,
Lambda y REST API, el diagnóstico EMRFS, el secreto HMAC y los controles
aislados. `PROJECT_STATUS.md` conserva los hitos de ambos lados. El merge
por sí solo no tocó módulos del paquete Silver. El ajuste posterior sí los
modificó y sustituye la revisión anterior del release.

Josué confirmó que `ceiba-retail-lakehouse-dev-silver-control` y
`ceiba-retail-lakehouse-dev-gold-control` están ACTIVE. Silver usa su control
con `(pipeline_id, record_id)` y lee Bronze en
`ceiba-retail-lakehouse-dev-etl-batches` con `(batch_id, stage)`. Terraform
protege los nombres de ambas tablas y la clave del histórico. El invocador
coteja esa clave antes de leerla y materializa en
`silver/_staging/execution_id=<id>/lote=historical/`. La política permite leer
versiones de aprobaciones solo bajo el prefijo de la revisión del job.

El esquema final todavía exige el inventario histórico autorizado con las
17 fuentes. Debe cotejarse el candidato con el esquema y publicarse su
versión exacta. También faltan la autorización del intento, verificar las
versiones de los artefactos en S3 y validar IAM efectivo e inmutabilidad
del staging. Los jobs siguen deshabilitados.

En una copia aislada, `terraform fmt -check`, `terraform validate` y los
siete planes de `tests/silver-gold.tftest.hcl` aprobaron con proveedor AWS
simulado. Para probar los valores por defecto se apartaron los dos
`.auto.tfvars` operativos solo en esa copia. Sigue el aviso previo de
deprecación de `expected_bucket_owner` en el diagnóstico EMRFS. Las pruebas
negativas de argumentos usan un plan sin proveedor para exigir un error
real de validación con Terraform 1.13.5.

## Reproducción local

Ejecutar desde la raíz del repositorio.

```bash
export UV_CACHE_DIR=/tmp/ceiba-uv
revision=75bfc70abfa1c45e57d7e3476b2f865a3ac5578a
release_root=$(mktemp -d /tmp/ceiba-silver-release.XXXXXX)
uv run --offline --no-sync python scripts/build_silver_release.py \
  --revision "$revision" --output-dir "$release_root/a"
uv run --offline --no-sync python scripts/build_silver_release.py \
  --revision "$revision" --output-dir "$release_root/b"
diff -qr "$release_root/a" "$release_root/b"
sha256sum "$release_root/a/"*
printf '%s' '{"keys":[],"schema_version":"1.0.0","stage":"silver-quarantine-authorization"}' \
  > "$release_root/quarantine-empty.json"
sha256sum "$release_root/quarantine-empty.json"
git show "$revision:pipelines/ingestion/schemas/landing_contract.json" |
  python3 -c 'import hashlib,json,sys; print(hashlib.sha256(json.dumps(json.load(sys.stdin),sort_keys=True,separators=(",",":")).encode()).hexdigest())'
```

Los archivos de entrada y aprobación finales dependen de referencias
oficiales entregadas por los responsables. Los comandos anteriores generan
archivos locales y no asignan VersionId ni escriben en AWS.
