# Ingesta incremental a Landing

Esta CLI valida y publica los lotes 01 y 02. Josue gestiona la ingesta y la
publicación. Juan recibe el manifiesto confirmado y mantiene la interpretación y
las transformaciones Bronze.

## Inspección local

Desde la raíz del repositorio, con Python 3.11 y las dependencias ya disponibles:

```bash
uv run --no-sync python -m pipelines.ingestion.ingest_incremental --batch lote_01
uv run --no-sync python -m pipelines.ingestion.ingest_incremental --batch lote_02
```

El directorio de datos por defecto es `~/proyectos/ceiba-data`. Si se usa
`--data-dir`, debe apuntar a la raíz que contiene `lotes/`. Se aceptan únicamente
los nombres del contrato en el directorio del lote seleccionado. La apertura
por descriptores de directorio requiere Linux o WSL y rechaza enlaces simbólicos,
archivos no regulares y archivos con más de un enlace duro.

Para cada archivo se lee un máximo de su tamaño contractual más un byte. Se
valida UTF-8 sin BOM, estructura, tamaño, conteos medidos y SHA-256 contra el
inventario aprobado. Los CSV se comprueban contra el orden de columnas del
esquema Bronze. En JSONL se validan los objetos raíz, los nombres de campos,
las claves repetidas y los elementos de cada arreglo. Los valores monetarios
se interpretan en Bronze. Los bytes validados se conservan en memoria para
enviar la misma copia, incluso si cambia un archivo local después de leerlo.
La variante de mayor tamaño conserva unos 43 MiB de entrada binaria, además de
memoria temporal para validación.

La inspección devuelve `VALIDATED`, tamaños, conteos y checksums. No inicializa
una sesión AWS ni carga `.env`. Los errores de contenido y proveedor se informan
mediante códigos sanitizados.

## Publicación después de recibir autorización

Antes de publicar, configurar estas variables en el entorno controlado de
ejecución aprobado por Josue:

| Variable | Valor |
|---|---|
| `CEIBA_LAKEHOUSE_BUCKET` | Nombre verificado del bucket Landing del entorno `dev`. |
| `CEIBA_LAKEHOUSE_OWNER` | ID de cuenta de 12 dígitos del propietario esperado del bucket. |

Mantener los valores fuera del repositorio, bajo control de quien administra
el despliegue. El valor de `--bucket` debe coincidir con la configuración. El
propietario esperado se toma de esa configuración y se envía como
`ExpectedBucketOwner` en todas las solicitudes S3 del publicador. Ejecutar y
confirmar el lote 01 antes de autorizar el lote 02.

```bash
export CEIBA_LAKEHOUSE_BUCKET="${CEIBA_LAKEHOUSE_BUCKET:?}"
export CEIBA_LAKEHOUSE_OWNER="${CEIBA_LAKEHOUSE_OWNER:?}"

uv run --no-sync python -m pipelines.ingestion.ingest_incremental \
  --batch lote_01 --execute --profile ceiba --bucket "${CEIBA_LAKEHOUSE_BUCKET:?}"

uv run --no-sync python -m pipelines.ingestion.ingest_incremental \
  --batch lote_02 --execute --profile ceiba --bucket "${CEIBA_LAKEHOUSE_BUCKET:?}"
```

La región es `us-east-2`. La CLI valida el lote completo y la configuración
antes de abrir la sesión. A continuación ejecuta `GetBucketVersioning` y solo
continúa si devuelve `Enabled`. Si está suspendido, falta el estado o la
consulta falla, se detiene antes de reservar el lote o escribir objetos.
Mantener el versionado activo y SSE-S3 durante toda la publicación.

### Permisos IAM del publicador

| Permiso | Recurso y uso |
|---|---|
| `s3:GetBucketVersioning` | Solo el bucket autorizado. Verifica el versionado con el propietario esperado. |
| `s3:ListBucket` | Solo el bucket autorizado. Permite que `HeadObject` distinga una clave ausente (`404`) de un acceso denegado (`403`). |
| `s3:GetObject` | Solo las seis claves de datos y las dos de manifiesto de esta ingesta. Autoriza `HeadObject` sobre la versión actual. |
| `s3:PutObject` | Las mismas ocho claves. Las escrituras son condicionales y usan SSE-S3. |
| `dynamodb:GetItem`, `dynamodb:PutItem` | Solo `ceiba-retail-lakehouse-dev-batches`. Se puede limitar a `lote_01` y `lote_02` con `dynamodb:LeadingKeys`. |

El publicador no necesita permisos de borrado, cambios de versionado, KMS ni
lectura por versión. El consumidor Glue necesitará `s3:GetObjectVersion` para
leer las versiones declaradas y `dynamodb:GetItem` para comprobar el estado.

## Objetos y manifiesto

| Lote | Objetos originales |
|---|---|
| 01 | `landing/incremental/lote=01/clientes.csv`, `detalle_factura.csv`, `facturas.csv`, `pagos_factura.csv` en el mismo prefijo |
| 02 | `landing/incremental/lote=02/clientes.jsonl` y `landing/incremental/lote=02/ventas.jsonl` |

Cada lote publica un manifiesto en
`artifacts/manifests/incremental/lote=<01|02>/_published.json`.

| Campo | Significado |
|---|---|
| `schema_version`, `contract_version`, `contract_sha256` | Las dos versiones son `1.0.0`. El hash identifica el contrato efectivo. |
| `batch_id`, `source_period`, `stage`, `status` | Identidad del lote, período de origen, `landing` y `PUBLISHED` en el manifiesto final. |
| `ingested_at`, `ingestion_date` | Instante de la reserva en UTC y fecha derivada en `America/Bogota`. Se conservan al recuperar. |
| `batch_sha256` | Hash del JSON canónico de la identidad, con archivos ordenados por nombre. Excluye destino, versiones S3, marcas de ingesta e intentos. |
| `files[]` | Cada entrada tiene `name`, `s3_key`, `version_id`, `format`, `encoding`, `size_bytes`, `records` y `sha256`. Solo `ventas.jsonl` añade `detail_records` y `payment_records`. |
| `totals` | Contiene `files`, `bytes` y `records`. `records` suma registros raíz de los archivos y excluye los elementos anidados. |

### Serialización y hashes

Para los objetos JSON se aplica exactamente
`json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("utf-8")`.
Las claves de todos los objetos se ordenan lexicográficamente. Los caracteres
fuera de ASCII se escapan, no se escribe BOM ni salto de línea final y se
rechazan `NaN` e infinitos. Los arreglos conservan su orden. El arreglo
`files` se ordena lexicográficamente por `name` antes de serializar.

- **`contract_sha256`** usa el objeto `{"landing": contrato_incremental, "source_schema": esquema_de_origen}`.
  `landing` es el JSON de configuración completo y `source_schema` contiene
  las definiciones completas de `cliente`, `factura`, `detalle_factura` y
  `pago_factura` de `historical_schema.json`.
- **`batch_sha256`** usa un objeto con `batch_id`, `source_period`,
  `contract_version`, `contract_sha256` y `files`. Cada archivo aporta todos
  los campos de su entrada final salvo `s3_key` y `version_id`.
- **`manifest_sha256`** usa los bytes del manifiesto final completo,
  exactamente como se escriben en S3. DynamoDB guarda ese hash junto a su
  clave y versión.
- **`files[].sha256`** usa los bytes originales de cada archivo. Todos los
  SHA-256 del contrato se representan con 64 caracteres hexadecimales en
  minúscula. Para el encabezado `ChecksumSHA256` de S3 se codifican en Base64
  los 32 bytes del digest.

El manifiesto aislado puede existir durante una recuperación. El consumidor
debe esperar a que DynamoDB confirme `PUBLISHED` y entregar a Bronze los objetos
de las versiones verificadas. El lote 02 contiene 42.832 objetos raíz y
192.480 elementos anidados. Las 235.312 filas proyectadas son una referencia
de conciliación para Bronze. El proceso Landing no genera Parquet.

## Control y recuperación

La clave DynamoDB es `(batch_id, stage=landing)`. Los atributos compartidos
son `batch_id`, `stage`, `status`, `batch_sha256`, `ingested_at` y `attempt`.
Durante los intentos se añaden `owner_token` y `lease_until`, que es un número
entero de segundos Unix. En `PUBLISHED` se retiran esos dos atributos y se
registran `manifest_key`, `manifest_version_id` y `manifest_sha256`.

Los atributos operativos `destination_bucket` y `destination_owner` se fijan
en la primera reserva y se conservan en todos los estados. Un reintento con
otro bucket o propietario se rechaza sin modificar la reserva ni escribir
datos o manifiestos. Una reserva anterior sin esos atributos requiere revisión
manual. La CLI no completa ni migra silenciosamente ese registro. Los atributos
de destino quedan fuera del manifiesto y del hash de identidad.

| Estado | Comportamiento |
|---|---|
| `IN_PROGRESS` | Reserva inicial condicional. Cada intento tiene un dueño y un lease de 120 segundos que se renueva antes de cada objeto, del manifiesto y de la confirmación final. |
| `FAILED_RETRYABLE` | Fallo transitorio. Repetir el mismo comando con el mismo contenido y destino. También se puede reclamar un intento en curso con lease vencido. |
| `BLOCKED` | Conflicto de metadatos, versiones o rechazo permanente. Revisar con Josue antes de continuar. Una entrada con otro hash se rechaza sin alterar el ítem existente. |
| `PUBLISHED` | Todos los objetos y el manifiesto fueron verificados. Una repetición coherente responde `ALREADY_PUBLISHED` con lecturas. |

Cada `PutObject` usa `IfNoneMatch="*"`, checksum SHA-256 y SSE-S3.
Las respuestas `409`, `412`, timeouts y fallos transitorios se reconcilian con
`HeadObject`. Un objeto presente solo se reutiliza si verifica tamaño, checksum,
cifrado y una versión válida. Se comparan las versiones devueltas por la
escritura y por la lectura cuando están disponibles ambas. El manifiesto
se construye solo después de comprobar todos los archivos. Si el manifiesto
se publicó pero DynamoDB no se confirmó, se verifica el mismo manifiesto
antes de completar la transición. La CLI no borra ni sobrescribe objetos.

Las escrituras condicionales de DynamoDB comparan estado, hash, destino, dueño,
intento y lease. El relevo cambia `owner_token` y aumenta `attempt` de forma
atómica. Después de un relevo efectivo, el dueño anterior no puede renovar,
confirmar ni cambiar el estado con una solicitud nueva o en tránsito.

La CLI comprueba localmente el lease antes de cada escritura S3 o cambio de
estado. Después de verificar el manifiesto, renueva el lease y exige más de
40 segundos de margen al enviar la confirmación. DynamoDB compara timestamps
calculados por el cliente. Una solicitud en tránsito puede aplicarse después
del instante de vencimiento si todavía no hubo relevo. El margen reduce esa
ventana operativa. Mantener el reloj sincronizado. Las solicitudes S3 en
tránsito también pueden finalizar, con las mismas claves y contenido verificado.
S3 y DynamoDB no comparten una transacción.

Para recuperar una carga parcial o una respuesta perdida, repetir el comando
con los originales y el destino de la reserva. Si el manifiesto existe, se
comprueba su contenido y versión antes de confirmar. Si DynamoDB ya confirmó,
una repetición coherente devuelve `ALREADY_PUBLISHED` mediante lecturas. Si
falta un objeto de un lote publicado o cambió su versión, la CLI da error y
conserva el registro existente. Detener el traspaso y revisar con Josue. La
CLI no recrea objetos faltantes de un lote publicado.

## Contrato para el futuro job incremental de Glue

| Argumento | Valor |
|---|---|
| `--bucket` | Nombre del bucket Landing aprobado, sin el prefijo `s3://`. |
| `--batch-id` | `lote_01` o `lote_02`. |
| `--manifest-key` | Clave S3 del manifiesto publicado, sin el nombre del bucket. |
| `--manifest-version-id` | Versión S3 del manifiesto confirmada en DynamoDB. |
| `--manifest-sha256` | SHA-256 hexadecimal de los bytes del manifiesto. |
| `--control-table` | Nombre simple de la tabla DynamoDB Landing. |
| `--etl-control-table` | Nombre simple de la tabla DynamoDB ETL independiente. |

El job deberá comprobar que el ítem `(batch_id, stage=landing)` está
`PUBLISHED` y que su clave, versión y hash de manifiesto coinciden con los
argumentos. Luego deberá recuperar esa versión exacta del manifiesto, verificar
el checksum sobre sus bytes y consumir las versiones de datos declaradas en
`files`. Terraform fija el bucket y los dos nombres de tabla. El
[handoff incremental](incremental-handoff.md) define las referencias por lote
y la confirmación de las salidas en la tabla ETL. Juan mantiene el job.

## Cierre de publicación Landing — 2026-12-01

Los resultados de esta sección fueron reportados por el operador. No se
volvieron a consultar recursos AWS durante la actualización documental. La
evidencia estructurada está en
`docs/evidence/incremental-landing-validation.json`.

| Lote | Archivos | Registros raíz Landing | Bytes | Ingested at UTC | Batch SHA-256 | Manifest key | Manifest version | Manifest SHA-256 |
|---|---:|---:|---:|---|---|---|---|---|
| lote_01, julio 2026 | 4 CSV | 236279 | 19285088 | `2026-12-01T20:52:25+00:00` | `070497de4791b4824ba5e6c122f6e1903811ec80ec5aed95c5baf9644a2e58fd` | `artifacts/manifests/incremental/lote=01/_published.json` | `URnU0ZUDQQeswB4afCR2eR8.y7CEK1R9` | `4795f260d0e82c1bfeaab1fe4c222760f7ba54befc258c3a211574a08c2ca737` |
| lote_02, agosto 2026 | 2 JSONL | 42832 | 45069838 | `2026-12-01T21:00:07+00:00` | `4cc98343b92e3f13dec597e37e94343aca6e1067bb841b6ac9150ee39a16b4fc` | `artifacts/manifests/incremental/lote=02/_published.json` | `MVNqcTFq.Kl.zQfEdzRV5BNWPzD7uS75` | `d44f62ab8d04fe895ff3e1bab654599e0850bba3b90424a5dce2af63772b1eec` |

El operador reportó estado DynamoDB `PUBLISHED`, intento 1, cifrado S3 AES256
y versionado habilitado para ambos lotes. La conciliación de manifiestos y
checksums contra resultados locales fue reportada como `RECONCILIATION PASSED`.
Una segunda ejecución secuencial reportó `ALREADY_PUBLISHED`, con archivos,
manifiesto y control sin cambios. Esto documenta idempotencia secuencial y no
constituye garantía absoluta ante ejecuciones concurrentes.

El consolidado reportado es 6 archivos, 279111 registros raíz y 64354926
bytes. Para lote_02 se reportan 2622 clientes, 40210 facturas, 150755 detalles
anidados y 41725 pagos anidados. Los 235312 registros normalizados de lote_02 y
los 471591 registros Bronze incrementales consolidados son conteos esperados
antes de deduplicación, no conteos físicos remotos ni resultados de ejecución
Bronze. No se recontaron físicamente los objetos remotos.

Las capturas locales de idempotencia de ambos lotes fueron verificadas
posteriormente desde WSL. Las seis comparaciones antes/después confirmaron
que los archivos, manifiestos y registros de control permanecieron sin cambios.
Los resultados se registraron en el JSON de evidencia sin consultar nuevamente
AWS.

### Prerrequisitos del handoff a Bronze

El invocador autorizado debe recibir `--batch-id`, `--manifest-key`,
`--manifest-version-id` y `--manifest-sha256` para cada lote. Glue debe
comprobar el registro DynamoDB Landing
`(batch_id, stage=landing)`, su estado `PUBLISHED` y las tres referencias del
manifiesto. Debe leer el manifiesto y cada objeto desde el `version_id`
registrado y comprobar sus checksums antes de procesar.

Terraform define `s3:GetObjectVersion` sobre las claves exactas de datos y
manifiestos Landing y `dynamodb:GetItem` en la tabla Landing con
`dynamodb:LeadingKeys` para los lotes 01 y 02. El rol Bronze incremental y su
política están sujetos a la activación del job y a revisión de permisos
efectivos antes de su ejecución.

Este cierre cubre Landing. Bronze incremental, Silver, Gold, Neon DW y el
endpoint REST siguen pendientes de implementación o verificación. El lote 03
permanece reservado para la demostración.

## Ejemplos completos de manifiestos sintéticos

Los tamaños, conteos, checksums y versiones corresponden a ejemplos
sintéticos. Cada archivo tiene un registro raíz. Se muestra JSON con
sangría para facilitar la lectura. En S3 se escriben bytes canónicos.

### Lote 01

```json
{
  "batch_id": "lote_01",
  "batch_sha256": "e24330784f4bdbedaea8b9aff3c7bbd155c267780392c117c8a9c41992cd9ebd",
  "contract_sha256": "a43a91a122edfe82196f38614423bc452ddd06d11c06e328b3449ea2c336c2e9",
  "contract_version": "1.0.0",
  "files": [
    {
      "encoding": "UTF-8",
      "format": "csv",
      "name": "clientes.csv",
      "records": 1,
      "s3_key": "landing/incremental/lote=01/clientes.csv",
      "sha256": "3c2c140e555b108e53d9da5a2f01098892aab778ca9dcea3b31eee539b8857c6",
      "size_bytes": 174,
      "version_id": "sintetica-01-01"
    },
    {
      "encoding": "UTF-8",
      "format": "csv",
      "name": "detalle_factura.csv",
      "records": 1,
      "s3_key": "landing/incremental/lote=01/detalle_factura.csv",
      "sha256": "cba0b71458a0ddc1ca005aa10d1c0b7dff48fbc6b3b0b100ea21fc96d90927c3",
      "size_bytes": 109,
      "version_id": "sintetica-01-02"
    },
    {
      "encoding": "UTF-8",
      "format": "csv",
      "name": "facturas.csv",
      "records": 1,
      "s3_key": "landing/incremental/lote=01/facturas.csv",
      "sha256": "df4ce4ba362d66a644059388811e8cea89214d5e5dd6ddbf3f1debd35ae8bc0b",
      "size_bytes": 156,
      "version_id": "sintetica-01-03"
    },
    {
      "encoding": "UTF-8",
      "format": "csv",
      "name": "pagos_factura.csv",
      "records": 1,
      "s3_key": "landing/incremental/lote=01/pagos_factura.csv",
      "sha256": "6875e5ca0fdcca09265b92f705d23810e6c5eedae7d6417bb9c055bf9a283a10",
      "size_bytes": 101,
      "version_id": "sintetica-01-04"
    }
  ],
  "ingested_at": "2026-12-02T03:00:00+00:00",
  "ingestion_date": "2026-12-01",
  "schema_version": "1.0.0",
  "source_period": "2026-07",
  "stage": "landing",
  "status": "PUBLISHED",
  "totals": {
    "bytes": 540,
    "files": 4,
    "records": 4
  }
}
```

### Lote 02

```json
{
  "batch_id": "lote_02",
  "batch_sha256": "c6b3559ad96bc5b05f8e1b953b8033cac99d0fcabd6968429cbd1a9dacb142ae",
  "contract_sha256": "a43a91a122edfe82196f38614423bc452ddd06d11c06e328b3449ea2c336c2e9",
  "contract_version": "1.0.0",
  "files": [
    {
      "encoding": "UTF-8",
      "format": "jsonl",
      "name": "clientes.jsonl",
      "records": 1,
      "s3_key": "landing/incremental/lote=02/clientes.jsonl",
      "sha256": "c6af52142a3c6141ba737778c5498aff1efe037c911db48e6dc1cb4ca068eb9d",
      "size_bytes": 245,
      "version_id": "sintetica-02-01"
    },
    {
      "detail_records": 1,
      "encoding": "UTF-8",
      "format": "jsonl",
      "name": "ventas.jsonl",
      "payment_records": 2,
      "records": 1,
      "s3_key": "landing/incremental/lote=02/ventas.jsonl",
      "sha256": "ebf355be64ee70bb109f1af58035be1863c826d37faab0379720a0466987718d",
      "size_bytes": 595,
      "version_id": "sintetica-02-02"
    }
  ],
  "ingested_at": "2026-12-02T03:00:00+00:00",
  "ingestion_date": "2026-12-01",
  "schema_version": "1.0.0",
  "source_period": "2026-08",
  "stage": "landing",
  "status": "PUBLISHED",
  "totals": {
    "bytes": 840,
    "files": 2,
    "records": 2
  }
}
```
