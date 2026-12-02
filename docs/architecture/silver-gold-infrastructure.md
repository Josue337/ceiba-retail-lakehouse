# Silver y Gold en Glue 5.0 | D20.9

Infraestructura local para Avance 2 en `us-east-2`, revisada contra el código de Juan David Guzman Perez en `bccab96`. Los controles y los jobs requieren activación explícita. El inventario histórico candidato sigue en el equipo local, con estado `VALIDATED` y `publication_authorized=false`.

## Controles y activación

| Recurso | Configuración |
|---|---|
| `ceiba-retail-lakehouse-dev-silver-control` y `ceiba-retail-lakehouse-dev-gold-control` | Dos tablas PAY_PER_REQUEST con `pipeline_id` y `record_id` de tipo String, cifrado en reposo con la clave administrada por AWS `aws/dynamodb`, sin TTL ni índices secundarios. El output `silver_gold_control_tables` entrega nombre y ARN por etapa. |
| `ceiba-retail-lakehouse-dev-{silver,gold}-role` | Un rol asumible por Glue y una política inline por etapa. Silver adjunta además `ceiba-retail-lakehouse-dev-silver-input`, una política de solo lectura para el inventario, las fuentes históricas y las autorizaciones que mantiene las listas exactas dentro de la cuota IAM. |
| `ceiba-retail-lakehouse-dev-{silver,gold}` | Instancias del recurso Glue de Fase 2. Glue 5.0 aporta Python 3.11 con `command.python_version = "3"`. Dos G.1X, 15 minutos, un run concurrente, cero reintentos, sin cola, bookmarks ni programación. |
| `/aws-glue/jobs/ceiba-retail-lakehouse-dev-{silver,gold}/{error,output}` | Dos grupos por job, con 14 días de retención. |

`silver_gold_control_enabled` vale `false` por defecto. Establecerlo en `true` con ambos jobs deshabilitados crea únicamente los controles. Cada job requiere además `enabled = true` en `phase2_glue_jobs`, script y ZIP bajo el mismo `artifacts/<etapa>/<commit Git de 40 caracteres>/`, y `artifact_approval` con `script_version_id`, `script_sha256`, `zip_version_id` y `zip_sha256`. Para Silver se requiere `historical_inventory_key`, con el prefijo propuesto `bronze/manifests/historical/`. Para Gold se requiere `hmac_secret_version_id`, el identificador de versión aprobado, de 32 a 64 caracteres. El valor de la clave HMAC permanece en Secrets Manager.

La aprobación registra la revisión y la identidad de los artefactos. Glue descarga el script y el ZIP por clave S3. Antes de habilitar cada job, verificar que la versión vigente de cada clave coincide con la aprobación, comparar los SHA-256 contra una compilación reproducible y mantener las claves de la revisión protegidas contra sobrescrituras mediante el flujo de publicación de artefactos. Las validaciones de Terraform comprueban formato y coherencia de rutas.

## Matriz de permisos

| Recurso / operación | Silver | Gold |
|---|---|---|
| Bronze histórico | `GetObjectVersion` de Parquet y `_published.json` en las 17 particiones históricas y de catálogos definidas en el contrato Landing, y en la clave aprobada del inventario consolidado | — |
| Bronze incremental | `GetObjectVersion` de manifiestos y Parquet en las dos corridas verificadas de lotes 01 y 02. `GetObject` para el HEAD actual de Parquet que usa `parquet_inventory`. `ListBucket` en los prefijos exactos de las cuatro tablas por corrida | — |
| Manifiestos de Silver y autorizaciones | `GetObjectVersion` en `manifests/silver-input/*.json` y `manifests/authorizations/*.json` | — |
| Controles upstream | `GetItem` en la tabla ETL de Bronze, `LeadingKeys` limitado a `lote_01` y `lote_02` | `GetItem` en el control Silver, `LeadingKeys = ceiba-retail` |
| Control propio | `GetItem` dentro de `TransactGetItems`, `PutItem` y `ConditionCheckItem` dentro de `TransactWriteItems`, `LeadingKeys = ceiba-retail` | Mismas operaciones, en el control Gold |
| Publicaciones Silver | `GetObject`, `GetObjectVersion`, `PutObject` y soporte multipart bajo `silver/runs/execution_id=<id>/` | `GetObjectVersion` de `_published.json` y Parquet bajo esas corridas. La aplicación debe cotejar la referencia con el control Silver antes de consumirla |
| Salida Gold | — | `GetObject`, `GetObjectVersion`, `PutObject` y soporte multipart bajo `gold/runs/execution_id=<id>/` |
| Materialización y temporales | Lectura, escritura y `DeleteObject` actual bajo `silver/_staging/execution_id=<id>/lote={historical,01,02}/` y `artifacts/temp/silver/` | Mismas operaciones en `artifacts/temp/gold/` |
| Infraestructura de ejecución | Lee las dos claves exactas de artefactos Silver. Consulta ubicación y versionado del bucket. Lista las rutas de trabajo y sondea sus ancestros. Escribe en los dos grupos de logs Silver | Mismos permisos en las rutas y grupos Gold |
| Secrets Manager | — | `GetSecretValue` en el ARN exacto de `customer-hmac`, condicionado por `secretsmanager:VersionId`. La publicación en Neon requiere otra identidad IAM |

`LeadingKeys` limita la partición y exige que esté presente. Para Bronze, `ConsistentRead=True` y la selección de `stage=bronze` se aplican en el lector. IAM no filtra la clave de ordenación ni la consistencia de ese `GetItem`. En el control propio, `dynamodb:EnclosingOperation` limita los permisos a las transacciones que `ControlStore` usa en lectura, claim, renovación, publicación y recuperación. [IAM para transacciones DynamoDB](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/transaction-apis-iam.html)

`ListBucket` en los ancestros de EMRFS exige prefijo con barra final, `delimiter=/` y `max-keys=1`. Aplica a `{silver,gold}/`, `{silver,gold}/runs/`, `artifacts/`, `artifacts/temp/` y, para Silver, `silver/_staging/` y el directorio de ejecución bajo staging. Las listas paginadas se limitan a prefijos de trabajo propios o al inventario exacto de tablas Bronze para Silver. El lote 03 queda fuera tanto de las entradas S3 como de las particiones del control Bronze autorizadas.

## Argumentos del job

| Origen | Argumentos |
|---|---|
| Glue | `--JOB_NAME` |
| Terraform, protegidos | `--bucket`, `--bucket_owner`, `--etl_control_table` (control propio), `--artifact_revision`, `--scriptLocation`, `--extra-py-files`, `--TempDir`, `--custom-logGroup-prefix`, `--job-language`, `--job-bookmark-option`, `--enable-spark-ui` |
| Invocador, por ejecución | `--execution_id` (32 caracteres hexadecimales minúsculos), `--input_manifest_key`, `--input_manifest_version_id`, `--input_manifest_sha256` |

El invocador autorizado debe permitir únicamente los cuatro argumentos dinámicos comunes y validar sus valores contra una autorización confiable. En Silver, `getResolvedOptions` recibe nombres con guion bajo. Juan debe cerrar cómo recibe cada job el nombre del control upstream y cómo Gold recibe el ARN y VersionId HMAC y la base temporal. Terraform prepara el alcance IAM de HMAC sin declarar argumentos Gold adicionales.

## Inventario y materialización exacta

1. Acordar con Juan el esquema final del inventario histórico, la clave S3, las reglas de autorización de cuarentena y el manifiesto consolidado `silver-input`. Usar el candidato local de 17 fuentes, 29 Parquet y 3.872.647 filas como base. Conservar por fuente las referencias versionadas de los manifiestos y por objeto la clave, VersionId, ETag, tamaño, SHA-256 y filas.
2. Cuando se autorice la publicación del inventario, vincularlo por clave, VersionId y SHA-256 al manifiesto consolidado junto con las dos publicaciones Bronze incrementales y la autorización de cuarentena. Silver verifica las referencias y coteja cada publicación incremental con la fila PUBLISHED, mediante lectura consistente, antes de abrir los Parquet. Los dos lotes incrementales suman 471.591 filas antes de deduplicar.
3. Para cada objeto aprobado, ejecutar `HeadObject` con la versión exacta y cotejar metadatos. Materializar con `CopyObject` indicando `CopySource.VersionId`, `CopySourceIfMatch`, el propietario esperado de ambos lados y SSE-S3. Usar un prefijo de ejecución nuevo y vacío. Verificar `CopySourceVersionId`, el VersionId de destino, ETag, tamaño y cifrado y reconciliar el inventario del prefijo. Spark lee rutas explícitas de los objetos materializados. La extensión de este mecanismo al histórico y la integración de su inventario son dependencias del código Silver.
4. Vincular el manifiesto de salida y sus versiones exactas a `CURRENT` con el fencing de `ControlStore`. El consumidor Gold debe resolver la referencia autorizada de Silver y usar sus versiones exactas. Acordar con Juan cómo se materializan los Parquet Silver para Gold.

## Dependencias y límites antes de activar

- Silver en `bccab96` se detiene antes de publicar. Juan debe conectar el inventario histórico versionado, el control Bronze upstream, la autorización de cuarentena, la escritura de salidas y la publicación transaccional. El esquema del inventario y la ruta propuesta requieren acuerdo.
- Gold en esa revisión carece de entrada Glue y de recuperación en `PublicationControl`. Quedan pendientes el lector de la publicación Silver, la configuración de HMAC en el runtime, la escritura de salidas y el contrato separado de publicación y recuperación en Neon. También se requieren los dos bundles reproducibles y su verificación.
- Los permisos por prefijo no demuestran que una corrida esté publicada. El código verifica el manifiesto y el control antes de consumir datos. IAM usa 32 signos `?` para el ID en S3, que solo imponen longitud. El runtime debe validar el formato hexadecimal, usar un prefijo de intento exclusivo y evitar sobrescrituras. Los roles no pueden borrar objetos de salida ni versiones. S3 admite nuevas versiones en las mismas claves, y la regla existente expira versiones no vigentes a los 30 días. Acordar retención y limpieza antes del piloto.
- Quedan por verificar en un piloto autorizado la autorización efectiva de AWS, el committer de Glue y los sondeos EMRFS, el tiempo y el costo con volumen completo, y la reconciliación de salidas antes de avanzar hacia Neon. Las pruebas de Terraform usan un proveedor simulado.

## Validación local

- Ruff pasó en lint y formato. Pytest obtuvo 399 aprobadas y 3 omitidas. Las omitidas requieren el runtime Spark de Glue.
- Terraform pasó las comprobaciones de formato y validación. Los 24 planes de prueba con proveedor simulado pasaron en una copia local inicializada sin `tfvars` operativos ni archivos de estado. La suite cubre los recursos existentes, el encendido independiente de las tablas, las condiciones de IAM y el runtime propuesto. El proveedor emitió el aviso existente por `expected_bucket_owner` del diagnóstico EMRFS.
- `git diff --check` pasó. No se ejecutaron operaciones remotas en AWS, Neon o GitHub.
