# Infraestructura Glue de la segunda entrega

Terraform define tres jobs opcionales en `us-east-2`.
El job histórico conserva su dirección `module.glue.aws_glue_job.bronze` y su
referencia a `artifacts/bronze/ee8e8c4/`. Los jobs nuevos reutilizan el bucket del
proyecto. Terraform define una tabla DynamoDB exclusiva para el control ETL.
Los tres jobs siguen deshabilitados. El checkpoint 168-B.4.4 revisa los
permisos estáticos del rol incremental antes del piloto.

## Activación

En la configuración del entorno, usar `phase2_glue_jobs` con las claves
`bronze-incremental`, `silver` y `gold`. Cada entrada es independiente y
`enabled` vale `false` por defecto. El ejemplo versionado deja las tres apagadas.

| Campo | Cuándo se requiere |
|---|---|
| `enabled` | Bronze incremental admite activación tras verificar su entrega. Terraform rechaza la activación de Silver y Gold hasta que se revisen sus roles, argumentos y contratos de datos. |
| `script_key`, `zip_key` | Obligatorios al habilitar. Las dos claves deben compartir exactamente el directorio `artifacts/<job>/<revisión>/` dentro del bucket existente. Cada revisión usa su propio directorio. |
| `output_prefixes` | Opcional. Terraform fija las raíces de salida de Bronze en `bronze/incremental/lote=01/runs/` y `bronze/incremental/lote=02/runs/`. Si se declara el campo para Bronze, debe contener ambas raíces sin barra final. Silver y Gold lo dejan vacío. |
| `role_arn` | Para Silver o Gold, cuando se apruebe su activación. El ARN debe ser de la cuenta del despliegue y corresponder a un rol distinto de los dos roles Bronze. Terraform asigna el rol dedicado de Bronze incremental. |
| `arguments` | Omitir o dejar vacío. La lista de argumentos personalizados permitidos en Terraform está vacía para cada job en este punto de control. |
| `worker_type`, `workers`, `timeout_minutes` | `G.1X`, exactamente 2 workers y entre 1 y 15 minutos enteros. El timeout predeterminado es 15 minutos. Cualquier ampliación requiere justificación y aprobación expresa. |

Antes de habilitar Bronze incremental, registrar la revisión de código
aprobada, la clave, el `VersionId` actual y el SHA-256 de cada artefacto
(script y ZIP). Verificar que existen y que cada versión y hash coincide con
la entrega aprobada. Glue descarga los artefactos por clave, así que las claves
aprobadas deben mantenerse sin sobrescrituras. Terraform comprueba la estructura
de las rutas. La verificación de objetos y la prueba de importación del ZIP se
realizan por separado. Crear la tabla ETL requiere su propia aprobación.
Habilitar Glue requiere otra aprobación, con los requisitos de piloto completos.

Los jobs usan Glue 5.0, `glueetl` con Python 3, clase `STANDARD`, una corrida
concurrente, cero reintentos, cola deshabilitada y bookmarks deshabilitados.
Terraform fija el mismo script en `command.script_location` y
`non_overridable_arguments["--scriptLocation"]`. Glue reconoce ese argumento
y da precedencia a `NonOverridableArguments` sobre los argumentos de la corrida.
También se fijan `--extra-py-files`, `--TempDir`, idioma, bookmarks y Spark UI.
El output `phase2_glue_jobs` enumera los nombres y ARN de los jobs habilitados.
[Documentación de los argumentos de Glue](https://docs.aws.amazon.com/glue/latest/dg/aws-glue-programming-etl-glue-arguments.html)

## Contrato de Bronze incremental

El [handoff de Landing](../ingestion/incremental-handoff.md) conserva las
referencias de manifiesto y los siete argumentos obligatorios del consumidor.

| Argumento | Procedencia |
|---|---|
| `--bucket` | `non_overridable_arguments`, nombre del bucket aprobado. |
| `--control-table` | `non_overridable_arguments`, nombre simple de la tabla Landing existente. |
| `--etl-control-table` | `non_overridable_arguments`, nombre simple de la tabla ETL independiente. Terraform exige que ambos nombres de tabla sean distintos. |
| `--batch-id`, `--manifest-key`, `--manifest-version-id`, `--manifest-sha256` | Se suministran juntos en cada ejecución autorizada. |

El invocador autorizado de `StartJobRun` debe admitir solo esos cuatro
argumentos de ejecución y validar que sus valores correspondan juntos a un
lote aprobado. Debe exigir los nombres exactos de las opciones y rechazar
argumentos adicionales, incluidos ajustes de Spark e inyección de dependencias.
Debe validar los campos de la solicitud y rechazar cambios de capacidad,
timeout, cola u otros parámetros de ejecución sin aprobar. La lista de
permitidos de Terraform cubre la configuración del job. El script usa
`parse_known_args`, por lo que el invocador debe aplicar su propia lista cerrada.

El consumidor debe leer DynamoDB con consistencia fuerte, validar el estado
`PUBLISHED` de `stage=landing` y comparar las referencias del manifiesto.
Después debe leer el manifiesto y los archivos por su versión exacta y
verificar sus checksums. El handoff contiene las referencias y los conteos
esperados por lote. El lote 03 queda reservado para la demostración final.

## Controles DynamoDB y autoridad de publicación

| Control | Tabla | Uso de Bronze |
|---|---|---|
| Landing | `${local.name_prefix}-batches` | Lectura consistente del ítem `(batch_id, stage=landing)` para confirmar la publicación de origen. |
| ETL | `${local.name_prefix}-etl-batches` | Lectura consistente y escrituras condicionales del ítem `(batch_id, stage=bronze)` para coordinar intentos y confirmar la publicación de salida. |

`aws_dynamodb_table.etl_batches` se define independientemente del job como
`PAY_PER_REQUEST`, con `batch_id` (S) como clave de partición y `stage` (S)
como clave de ordenación. Usa cifrado en reposo con la clave DynamoDB
administrada por AWS (`alias/aws/dynamodb`), etiquetas comunes y `Name`. La
configuración inicial omite índices secundarios y TTL y desactiva PITR y
protección de borrado. Expone `etl_control_table_name` y
`etl_control_table_arn`. El checkpoint implementa la tabla en Terraform.
[Opciones de cifrado del proveedor](https://registry.terraform.io/providers/hashicorp/aws/latest/docs/resources/dynamodb_table#server_side_encryption)

El manifiesto de una corrida se escribe en
`bronze/incremental/lote=<01|02>/runs/<id>/_published.json` y se vuelve a leer
por versión para verificarlo. La autoridad de publicación es el `PutItem`
condicional que marca el ítem ETL como `PUBLISHED` y confirma la clave,
versión y SHA-256 del manifiesto. Los consumidores deben resolver la salida
desde ese ítem y verificar la identidad de la publicación. Una corrida cuyo
manifiesto existe en S3 puede seguir pendiente de confirmación en DynamoDB.

## Permisos de ejecución

El rol dedicado, su política en línea y dos grupos de logs con retención de
14 días se crean al habilitar Bronze incremental. En la matriz, `corrida`
representa `bronze/incremental/lote=<01|02>/runs/<id>` y `tabla` representa
`<corrida>/fuente=<tabla>`, con `cliente`, `factura`, `detalle_factura` y
`pago_factura` como nombres literales admitidos por el patrón. `temporal`
representa `artifacts/temp/bronze-incremental`, el mismo prefijo que configura
el argumento protegido `--TempDir`.

| Acciones | Recurso | Condiciones y uso |
|---|---|---|
| `s3:GetObjectVersion` | Seis claves de datos Landing y dos manifiestos del [handoff](../ingestion/incremental-handoff.md) | ARN exacto por clave. El consumidor pasa y verifica cada `VersionId`. |
| `s3:GetObject` | Claves exactas del script y ZIP de la revisión aprobada | Descarga de artefactos por clave. |
| `s3:GetBucketLocation`, `s3:GetBucketVersioning` | ARN exacto del bucket | Ubicación y verificación de versionado `Enabled`. |
| `s3:ListBucket` | ARN exacto del bucket | `StringLike` sobre `s3:prefix` con `<tabla>/*` y `<temporal>/*`. Acepta el prefijo con barra final y sus descendientes. |
| `s3:GetObject` | `<tabla>`, `<tabla>/*` y `<temporal>/*` | Lecturas Parquet, `HeadObject` para inventario y sondeo de la clave de tabla. |
| `s3:PutObject`, `s3:AbortMultipartUpload` | `<tabla>/*` y `<temporal>/*` | Escritura y aborto de cargas multipart incompletas. Aplica la denegación de publicación anidada indicada abajo. |
| `s3:PutObject`, `s3:GetObjectVersion` | `<corrida>/_published.json` | Publicación, verificación por versión y relectura de una publicación confirmada. |
| **Deny** `s3:PutObject`, `s3:GetObjectVersion` | `bronze/incremental/lote=<01\|02>/runs/*/*/_published.json` | Reserva el nombre de publicación para el hijo directo de una corrida. Bloquea barras en el ID de manifiesto y la escritura de ese nombre bajo las tablas. |
| `dynamodb:GetItem` | ARN exacto de Landing | `ForAllValues:StringEquals` en `dynamodb:LeadingKeys` para `lote_01` y `lote_02`, con `Null=false`. |
| `dynamodb:GetItem`, `dynamodb:PutItem` | ARN exacto de ETL | Misma restricción de lotes y presencia de `dynamodb:LeadingKeys`. |
| `logs:CreateLogGroup`, `logs:CreateLogStream`, `logs:PutLogEvents` | Dos grupos de logs del job y sus streams | Alcance de grupo o stream según la acción. |

`LeadingKeys` restringe `batch_id`. La selección de `stage`, que es la sort
key, corresponde a la aplicación. El rol podría escribir en otra etapa de
la tabla ETL para esos lotes si cambia el código. Cualquier futuro permiso
ETL a Silver o Gold requiere revisar ese límite. El rol carece de `Scan`,
`UpdateItem`, `DeleteItem`, borrado S3, listado multipart, escritura Landing o
de artefactos de código, y permisos Glue Catalog, Neon o Secrets Manager.
[Condiciones DynamoDB](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/specifying-conditions.html)
[Permisos por operación S3](https://docs.aws.amazon.com/AmazonS3/latest/userguide/using-with-s3-policy-actions.html)

### Reconciliación de los hallazgos HIGH

El [writer incremental](../../pipelines/bronze/incremental_writer.py) llama
a `ListObjectsV2` con la barra final de la tabla y pasa esa misma URI a
`data.write.mode("errorifexists").parquet(uri)`. Para reconciliar la salida,
lista bajo la tabla y usa `HeadObject` y lecturas Spark de las claves Parquet.
El [job](../../pipelines/bronze/incremental_job.py) publica el manifiesto como
hijo directo de la corrida. Las rutas locales `.staging-<id>` construidas en
`historical.py`, `lote_01.py` y `lote_02.py` pertenecen a otros writers.

| Ruta u operación | Resultado estático | Evidencia pendiente |
|---|---|---|
| `<tabla>/part-*.parquet`, `<tabla>/_SUCCESS`, `<tabla>/_temporary/0/.../part.parquet` | Coinciden con `<tabla>/*` para escritura, lectura, aborto multipart y listado de prefijos. La afirmación de que todos los temporales están fuera de IAM queda refutada por estos patrones. | Confirmar qué claves y operaciones usa el committer efectivo. |
| `<temporal>/` y sus descendientes | Cubiertos por el prefijo dedicado de `--TempDir`. | Confirmar si el runtime escribe allí y qué operaciones usa. |
| `<corrida>/_temporary/...`, temporales junto a la tabla, temporales de otro job, listado del bucket o de raíces padre | Fuera de los permisos concedidos. El código incremental no solicita esas rutas para escribir Parquet. | Cualquier acceso a esas rutas por Glue 5.0 es una hipótesis hasta capturar llamadas del conector. |
| Clave exacta `<tabla>` sin barra final | Admite `GetObject`, que autoriza `HeadObject`. El listado exige la barra final. | Verificar manejo de tabla inicialmente ausente. Un sondeo puede devolver `403` con permisos de listado restringidos. |
| Borrado S3, listado multipart y renombrado que requiera borrado en S3 | El rol carece de permisos para esas operaciones. | Confirmar si commit, abort o recuperación los requieren. |

[Comprobación de ruta en Spark 3.5.4](https://github.com/apache/spark/blob/v3.5.4/sql/core/src/main/scala/org/apache/spark/sql/execution/datasources/InsertIntoHadoopFsRelationCommand.scala)
[Permisos de HeadObject](https://docs.aws.amazon.com/AmazonS3/latest/API/API_HeadObject.html)
[Opciones de Glue y del committer Parquet](https://docs.aws.amazon.com/glue/latest/dg/aws-glue-programming-etl-glue-arguments.html)

### Alcance de los patrones S3

IAM aplica comodines de texto. Cada `?` ocupa un carácter, incluida una
barra, y `*` admite cero o más caracteres, incluidas barras. Para Parquet y
`ListBucket`, los 32 `?` permiten, por ejemplo, 15 caracteres, una barra y
16 caracteres antes de `/fuente=cliente/`. Después de esa etiqueta literal,
el comodín final puede abarcar cualquier descendiente. El patrón admite
objetos auxiliares y marcadores de directorio además de Parquet. Para los
manifiestos, la denegación explícita exige un hijo directo y el ID sigue
admitiendo 32 caracteres no hexadecimales. El código genera el ID con
`uuid.uuid4().hex` y valida `[a-f0-9]{32}` al construir la ruta de tabla.
También valida el lote, el inventario de tablas y la identidad del manifiesto.

Los comodines comienzan después de las raíces literales aprobadas. Las claves
que coinciden conservan el bucket y la raíz de lote 01, lote 02 o el prefijo
temporal dedicado. Un nombre de tabla hermano directamente bajo un ID normal
queda fuera del permiso. Una etiqueta de tabla adicional dentro del tramo
variable o después de una tabla admitida puede formar parte de una clave
literal autorizada. Una secuencia `../` que coincide con el patrón forma parte
de esa clave en S3, mientras que una clave hermana normalizada se evalúa por
su propio prefijo. La validación del writer evita generar esas rutas.
[Comodines en ARN S3](https://docs.aws.amazon.com/AmazonS3/latest/userguide/security_iam_service-with-iam.html)
[Nombres de claves S3](https://docs.aws.amazon.com/AmazonS3/latest/userguide/object-keys.html)

### Pruebas reproducibles

`uv run --locked --no-sync --offline --no-cache pytest -q tests/unit/test_bronze_incremental_iam.py`
evalúa las expresiones HCL en un directorio temporal con Terraform Console,
sin proveedores y con valores sintéticos. Pytest compara los patrones y
condiciones de la política dedicada y comprueba el wiring de los argumentos
protegidos y los valores deshabilitados. La evaluación cubre coincidencias,
denegaciones implícitas y la denegación explícita del manifiesto. Una
simulación IAM real y la autorización efectiva de toda la cuenta quedan
fuera de esta comprobación.

## Concurrencia, retención y recuperación

- El job admite una corrida concurrente por definición de Glue. El control
  ETL compara identidad, estado, dueño, intento y lease al actualizar. El
  lease dura una hora, usa tiempo de cliente y se renueva por fases. Una
  escritura S3 puede terminar después del vencimiento o relevo, dentro del
  prefijo del dueño anterior. El cambio de dueño impide que ese intento
  confirme en DynamoDB. S3 y DynamoDB tienen confirmaciones independientes.
- El código inventaría versiones, tamaños y ETag antes y después de validar
  el Parquet. Spark relee las URI por clave y `HeadObject` observa la versión
  actual. Esas comprobaciones dejan una ventana de cambio entre solicitudes
  y después de la última observación. El rol puede crear nuevas versiones
  bajo las rutas autorizadas y el `PutObject` del manifiesto carece de una
  condición de creación única. Antes del piloto, acordar la protección de
  los prefijos confirmados y la lectura de las versiones registradas.
- El lifecycle vigente expira versiones no actuales tras 30 días y aborta
  cargas multipart incompletas tras 7 días. Los resultados huérfanos que
  sigan como versión actual pueden permanecer. Conservar las versiones de
  manifiestos y Parquet referenciadas por DynamoDB durante la ventana acordada
  de consumo y recuperación. Si pueden volverse no actuales, revisar la
  retención antes de activar. El lifecycle queda fuera de este checkpoint.
- Ante una respuesta perdida o un fallo parcial, leer consistentemente el
  ítem ETL. Si está `PUBLISHED`, verificar el manifiesto y su inventario y
  esperar `ALREADY_PUBLISHED` si coinciden. Si está `FAILED_RETRYABLE`, o queda
  `IN_PROGRESS` con lease vencido, repetir con la misma identidad Landing.
  El intento usa un nuevo prefijo. Revisar manualmente `BLOCKED` y cualquier
  publicación con una versión faltante o divergente. Conservar corridas
  huérfanas para diagnóstico hasta contar con una limpieza autorizada que
  compruebe las referencias vigentes. PITR está desactivado en esta fase.

## Pendientes antes del piloto

- **Todos los jobs.** Juan debe entregar los scripts, ZIP, SHA-256, contratos
  y argumentos, versiones de dependencias y evidencia de compatibilidad con
  Glue 5.0. Registrar la revisión aprobada y verificar existencia, `VersionId`
  actual y SHA-256 de ambos artefactos antes de habilitar.
- **Bronze incremental.** Verificar el contrato de siete argumentos, el
  invocador autorizado, la importación del ZIP y la lectura por versión.
  Validar el committer efectivo en Glue 5.0 con la política restringida antes
  de aprobar el procesamiento de lotes. Cubrir escritura Parquet, sondeos y
  listados del conector, fallo multipart y reintento el mismo lote. Ejercitar
  concurrencia, pérdida y recuperación del lease, y fallos entre S3 y la
  confirmación condicional en DynamoDB.
  Cualquier llamada adicional exige evidencia del runtime y revisión de
  alcance. Si el committer exige borrado, coordinar con Juan una configuración
  o implementación compatible con los permisos del piloto.
- **Silver.** Revisar con Juan el contrato de entrada de Bronze, las salidas,
  las reglas de deduplicación y de calidad y los argumentos del job. Validar
  la confianza, permisos efectivos y `iam:PassRole` de su rol antes de retirar
  el bloqueo de activación.
- **Gold.** Revisar con Juan el contrato de entrada de Silver, el modelo
  dimensional, las salidas y los argumentos del job. Validar la confianza,
  permisos efectivos y `iam:PassRole` de su rol antes de retirar el bloqueo de
  activación. Acordar la interfaz con Neon DW si el job participa en la
  publicación.
- Acordar si los jobs registran tablas o particiones, consultan otras etapas
  de DynamoDB, usan métricas adicionales o publican en Neon DW. Estos
  permisos y dependencias se revisan con el código entregado.
- Definir retención de temporales y resultados incompletos. El ciclo de vida
  actual no expira automáticamente todos los temporales en su versión
  actual. Revisar además que el ciclo de vida no elimine versiones que el
  handoff o el piloto necesiten conservar.

## Plan y Apply reportados en 167.8.2

El operador reportó los siguientes resultados para la rama
`feat/phase2-glue-infrastructure` sobre el commit base `9ff2715`, con los
tres jobs deshabilitados. Esta actualización documenta los resultados
reportados sin consultar AWS ni repetir las operaciones de Terraform.

| Operación | Altas | Modificaciones | Bajas | Resultado |
|---|---:|---:|---:|---|
| Plan real en AWS | 0 | 0 | 0 | Solo propuso añadir el output `phase2_glue_jobs` con mapa vacío (`{}`). |
| Apply | 0 | 0 | 0 | Finalizó satisfactoriamente y conservó los 26 recursos administrados existentes. |

Bronze incremental, Silver y Gold quedaron preparados en Terraform y sin
desplegar. El rol IAM dedicado, su política y los grupos de logs de Bronze
incremental también quedaron sin desplegar. No hubo corridas de los jobs
nuevos ni procesamiento del lote 03.

Se corrigieron los siete hallazgos de la auditoría independiente. Pasaron 40
casos sintéticos y 11 casos de restricciones de prefijos S3. Se verificaron
nueve argumentos protegidos y el grafo de Terraform confirmó las 11
dependencias de seguridad y logs de Bronze histórico. Pasaron `terraform fmt`,
`terraform fmt -check`, `terraform validate` y `git diff --check`.
Los resultados se registran en la
[evidencia estructurada](../evidence/phase2-glue-infrastructure-validation.json).

## Plan esperado

Con `phase2_glue_jobs = {}` y sin diferencias en el entorno, el único recurso
nuevo esperado es `aws_dynamodb_table.etl_batches`, con sus dos outputs.
El output `phase2_glue_jobs` conserva el mapa vacío. Esta expectativa se
deriva de la configuración del checkpoint 168-B.4.4. La política y el rol de
Bronze incremental, los dos grupos de logs y el job quedan ausentes con esa
configuración.

Habilitar únicamente Bronze incremental agrega un Glue Job, un rol, una
política en línea y dos grupos de logs, si todavía no existen en el estado.
El job espera su política IAM y los grupos de logs que esta referencia.
Revisar un plan autorizado y comprobar que conserva las direcciones de los
recursos existentes.
Deshabilitar un job ya desplegado elimina su instancia del mapa de Terraform
y el plan puede proponer su baja y la de sus recursos asociados. El ciclo
de vida de la tabla ETL es independiente de esa opción.

## Despliegue de tabla ETL — checkpoint 168-B.8.1

El operador reportó en `feat/bronze-etl-infrastructure`, sobre `ac72bac`,
un plan de 1 alta, 0 cambios y 0 bajas. El único recurso nuevo fue
`aws_dynamodb_table.etl_batches`. El archivo guardado se reportó como
`bronze-etl-disabled.tfplan`; no forma parte de esta revisión documental.
El apply reportado terminó con 1 alta, 0 cambios y 0 bajas en 9 segundos.
Después quedaron 28 recursos administrados en `us-east-2` y
`phase2_glue_jobs = {}`.

El operador reportó la tabla `ceiba-retail-lakehouse-dev-etl-batches` en
estado ACTIVE, `PAY_PER_REQUEST`, claves String `batch_id` y `stage`, SSE
habilitado con KMS, protección contra borrado desactivada, PITR desactivado y
TTL desactivado. `ItemCount` se reportó como 0; es una métrica aproximada y
no representa un conteo exacto en tiempo real. En lecturas consistentes, el
control Landing para `lote_01` y `lote_02` estaba `PUBLISHED`; los controles
ETL para `stage=bronze` eran nulos. El `list-jobs` reportado incluyó solo el
job histórico `ceiba-retail-lakehouse-dev-bronze`; no se activaron jobs
incremental, Silver ni Gold. Todos estos datos son `operator_reported` y no
una comprobación independiente de AWS. Ver
[evidencia estructurada](../evidence/bronze-etl-infrastructure-validation.json).

La auditoría independiente dio **APPROVED FOR PLAN** a la tabla con jobs
deshabilitados y **NOT READY** a la activación de Bronze. Las 56 pruebas
IAM aprobadas evalúan estáticamente patrones y condiciones extraídos de
Terraform; no demuestran autorización efectiva en AWS. La suite completa
anterior reportó 287 passed y 3 skipped. Ruff pasó y reportó 70 archivos
formateados; Terraform fmt, validate y `git diff --check` pasaron. El operador
confirmó también `terraform validate` en WSL.

### Requisitos pendientes de 168-C

Antes de activar Bronze: validar el invocador autorizado, su lista cerrada
de argumentos y correspondencia de lote; verificar existencia y revisión de
los artefactos, sus VersionId y SHA-256, e importación del ZIP; comprobar el
committer efectivo en Glue 5.0 dentro del alcance IAM; resolver aislamiento
ETL por `stage`; ejercitar concurrencia, leases, recuperación y fallos parciales
S3/DynamoDB; acordar retención de versiones, salidas temporales y limpieza de
resultados huérfanos; y comprobar autorización AWS efectiva por separado de
las pruebas estáticas. Los tres jobs continúan deshabilitados hasta completar
estos puntos y sus aprobaciones. No procesar lote 03 antes de la demostración.
