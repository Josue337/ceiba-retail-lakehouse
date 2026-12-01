# Infraestructura Glue de la segunda entrega

El punto 167.5 añade la configuración de tres jobs opcionales en `us-east-2`.
El job histórico conserva su dirección `module.glue.aws_glue_job.bronze` y su
referencia a `artifacts/bronze/ee8e8c4/`. Los jobs nuevos reutilizan el bucket del
proyecto. Bronze incremental también reutiliza la tabla DynamoDB de control.
Las cuatro bases del catálogo siguen disponibles para los contratos de salida.

## Activación

En la configuración del entorno, usar `phase2_glue_jobs` con las claves
`bronze-incremental`, `silver` y `gold`. Cada entrada es independiente y
`enabled` vale `false` por defecto. El ejemplo versionado deja las tres apagadas.

| Campo | Cuándo se requiere |
|---|---|
| `enabled` | Bronze incremental admite activación tras verificar su entrega. Terraform rechaza la activación de Silver y Gold hasta que se revisen sus roles, argumentos y contratos de datos. |
| `script_key`, `zip_key` | Obligatorios al habilitar. Las dos claves deben compartir exactamente el directorio `artifacts/<job>/<revisión>/` dentro del bucket existente. Cada revisión usa su propio directorio. |
| `output_prefixes` | Obligatorio para Bronze incremental. Introducir solo los prefijos de escritura aprobados, sin barra final. Se admite una ruta bajo `bronze/incremental` o una partición `bronze/fuente=<tabla>/lote=01` o `lote=02`, incluidos sus subprefijos. |
| `role_arn` | Para Silver o Gold, cuando se apruebe su activación. El ARN debe ser de la cuenta del despliegue y corresponder a un rol distinto de los dos roles Bronze. Terraform asigna el rol dedicado de Bronze incremental. |
| `arguments` | Omitir o dejar vacío. La lista de argumentos personalizados permitidos en Terraform está vacía para cada job en este punto de control. |
| `worker_type`, `workers`, `timeout_minutes` | `G.1X`, exactamente 2 workers y entre 1 y 15 minutos enteros. El timeout predeterminado es 15 minutos. Cualquier ampliación requiere justificación y aprobación expresa. |

Antes de habilitar un job, verificar la existencia, el `VersionId` actual y el
SHA-256 de cada objeto real contra la entrega acordada. Glue descarga los
artefactos por clave, así que las claves aprobadas deben mantenerse sin
sobrescrituras. Terraform comprueba la estructura de las rutas. La verificación
de los objetos y la prueba de importación del ZIP se realizan por separado.

Los jobs usan Glue 5.0, `glueetl` con Python 3, clase `STANDARD`, una corrida
concurrente, cero reintentos, cola deshabilitada y bookmarks deshabilitados.
Terraform fija el mismo script en `command.script_location` y
`non_overridable_arguments["--scriptLocation"]`. Glue reconoce ese argumento
y da precedencia a `NonOverridableArguments` sobre los argumentos de la corrida.
También se fijan `--extra-py-files`, `--TempDir`, idioma, bookmarks y Spark UI.
El output `phase2_glue_jobs` enumera los nombres y ARN de los jobs habilitados.
[Documentación de los argumentos de Glue](https://docs.aws.amazon.com/glue/latest/dg/aws-glue-programming-etl-glue-arguments.html)

## Entrada de Bronze incremental

El [handoff de Landing](../ingestion/incremental-handoff.md) conserva las
referencias de manifiesto y los seis argumentos para el consumidor.

| Argumento | Procedencia |
|---|---|
| `--bucket`, `--control-table` | Terraform fija los valores del entorno. |
| `--batch-id`, `--manifest-key`, `--manifest-version-id`, `--manifest-sha256` | Se suministran juntos en cada ejecución autorizada. |

El invocador autorizado de `StartJobRun` debe admitir solo esos cuatro
argumentos de ejecución y validar que sus valores correspondan juntos a un
lote aprobado. Debe rechazar argumentos adicionales, incluidas dependencias
y ajustes de Spark, así como cambios de capacidad, timeout o cola en campos
de la solicitud. La lista de permitidos de Terraform se aplica a la
configuración del job. La solicitud de ejecución requiere su propia validación.

El consumidor debe leer DynamoDB con consistencia fuerte, validar el estado
`PUBLISHED` de `stage=landing` y comparar las referencias del manifiesto.
Después debe leer el manifiesto y los archivos por su versión exacta y
verificar sus checksums. Los valores por lote y los conteos esperados están en
el handoff. El lote 03 queda reservado para la demostración final. La
concurrencia configurada es por job. Coordinar las etapas de forma secuencial.

## Permisos de ejecución

El rol de Bronze incremental y sus dos grupos de logs con retención de 14
días se crean al habilitar ese job. El permiso de escritura queda limitado a
las ubicaciones aprobadas de Bronze y su área temporal.

| Acciones | Alcance |
|---|---|
| `s3:GetObjectVersion` | Las seis claves de entrada y las dos de manifiesto indicadas en el contrato y el handoff. La política permite versiones de esas ocho claves. El consumidor fija el `VersionId` que corresponde a la ejecución. |
| `s3:GetObject` para artefactos | Solo las claves de script y ZIP declaradas. |
| `s3:GetBucketLocation` | El bucket existente. |
| `s3:ListBucket` | Solo las solicitudes con `s3:prefix` que empiece por una ruta aprobada de salida o temporal seguida de `/`. El consumidor debe incluir ese delimitador al listar una ruta. |
| `s3:GetObject`, `s3:PutObject`, `s3:AbortMultipartUpload` | Objetos dentro de esos prefijos de salida y temporales. |
| `dynamodb:GetItem` | Tabla existente, con `dynamodb:LeadingKeys` limitado a `lote_01` y `lote_02`. Esta condición restringe `batch_id`. El consumidor debe seleccionar y validar `stage=landing`. |
| `logs:CreateLogGroup`, `logs:CreateLogStream`, `logs:PutLogEvents` | Dos grupos del job y sus streams según la acción. |

El rol de Bronze incremental carece de escritura Landing, borrado S3,
actualización de DynamoDB, operaciones Glue Catalog y acceso a secretos.
Silver y Gold requieren roles externos revisados. Antes de habilitarlos,
confirmar la confianza en `glue.amazonaws.com`, los permisos efectivos para
sus artefactos, datos, catálogos y logs, y el permiso `iam:PassRole` del
principal de despliegue.

## Pendientes antes del piloto

- **Todos los jobs.** Juan debe entregar los scripts, ZIP, SHA-256, contratos
  y argumentos, versiones de dependencias y evidencia de compatibilidad con
  Glue 5.0. Verificar las versiones de los objetos de cada entrega antes de
  habilitarla.
- **Bronze incremental.** Acordar las rutas de salida, el método de escritura
  Parquet y el marcador de publicación. Confirmar que el consumidor reconoce
  los argumentos del handoff y que el invocador autorizado valida los cuatro
  argumentos de lote. Probar la importación del ZIP, la lectura por versión
  y el committer de Spark en el piloto. Si la escritura requiere borrado de
  temporales, operaciones multipart adicionales o listado de un prefijo
  padre, identificar la operación y autorizar el alcance mínimo.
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

## Plan esperado al habilitar Bronze incremental

Habilitar únicamente Bronze incremental agrega un Glue Job, un rol, una
política en línea y dos grupos de logs, si todavía no existen en el estado.
El job espera su política IAM y los grupos de logs que esta referencia.
Revisar un plan autorizado y comprobar que conserva las direcciones de los
recursos existentes.
Deshabilitar un job ya desplegado elimina su instancia del mapa de Terraform
y el plan puede proponer su baja y la de sus recursos asociados.

## Siguiente actividad

La siguiente actividad de Cloud Engineering es aprovisionar el Neon Data
Warehouse.
