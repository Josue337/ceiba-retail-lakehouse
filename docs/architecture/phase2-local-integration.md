# Integración local de Silver, Gold y API

## Silver

Silver recibe el manifiesto consolidado `1.0.0` por clave, VersionId y
SHA-256. Para cada lote incremental permitido, la referencia debe corresponder
a la ruta del lote y coincidir con su registro Bronze `PUBLISHED` antes de
leer el manifiesto. El lector reutiliza las comprobaciones ya implementadas de
objetos, versiones, esquemas y conteos. Los datos de Landing permanecen
fuera de esta ruta.

Para el histórico se propone una referencia en
`bronze/historical-inventories/<archivo>.json`. Se necesita un inventario
oficial entregado por el propietario de los datos. Este formato se define
para el intercambio y no asigna claves, versiones ni hashes a inventarios
reales.

| Campo | Regla |
| --- | --- |
| `schema_version`, `stage` | `1.0.0`, `bronze-historical-inventory` |
| `contract_sha256` | SHA-256 canónico que devuelve `pipelines.bronze.landing.load_contract()` |
| `sources` | Exactamente las 17 fuentes del contrato histórico |
| `sources.<fuente>.rows` | Conteo definido por el contrato de la fuente |
| `sources.<fuente>.objects` | Lista no vacía con `key`, `version_id`, `size_bytes`, `etag` para cada Parquet |
| `key` | Objeto Parquet directo de `bronze/fuente=<fuente>/lote=<historical o catalogs>/` |

La versión exacta de la autorización de exclusiones viaja en el manifiesto de
entrada. El documento contiene `schema_version=1.0.0`,
`stage=silver-quarantine-authorization` y `keys` con las claves compuestas
`cod_tienda`, `prefijo`, `numero`. En la prueba sintética `keys` es una
lista vacía. El validador compara las exclusiones con los diagnósticos y
rechaza discrepancias. Silver exige claves únicas, ausencia de conflictos
operacionales pendientes y conciliación independiente de importes por familia.
Cada familia usa hijos del mismo lote. Detalles y pagos se agregan por separado.

La ejecución toma un lease cuyo propietario comparte el ID del intento de
Glue y de los prefijos. Los Parquet se verifican por esquema, conteo y
diferencia multiconjunto en ambas direcciones. El manifiesto lleva huella de
entrada, generación, auditoría de exclusión e inventario. El adaptador local
usa tamaño y SHA-256 de archivo. El distribuido registra tamaño, ETag y
VersionId de S3. El coordinador avanza `CURRENT` después de persistir y
verificar el manifiesto. Los prefijos parciales quedan asociados al intento.
La siguiente ejecución requiere otro ID.

## Gold y PostgreSQL

Gold comprueba el `CURRENT` de Silver y su `RUN` publicado. Valida el
manifiesto persistido y el inventario Parquet antes de reutilizar las
transformaciones de dimensiones y hechos. La identidad Gold incluye la
referencia exacta de Silver, la versión HMAC, la base temporal y el modelo
`optimized-v1`.

Para una base aislada nueva, aplicar `001_dimensional_model.sql`, luego
`sql/bootstrap/optimized_storage.sql` y luego `002` a `013` en orden.
El bootstrap exige tablas vacías y precede a las vistas. Reproduce las dos
optimizaciones del benchmark del proyecto:

- Identificadores sustitutos y sus referencias de 32 bits. El número de factura
  de origen sigue siendo `bigint`.
- HMAC de cliente en 32 bytes binarios con restricción de longitud. Los importes
  conservan sus columnas `numeric`.

El cargador usa una tabla temporal a la vez y transmite filas con COPY.
Resuelve claves naturales a sustitutas, actualiza solo filas distintas, e
inserta claves nuevas. Rechaza referencias sin resolver, claves repetidas,
versiones antiguas de factura y snapshots que omiten claves ya publicadas.
Una exclusión posterior de una clave existente requiere una migración revisada.
Valida conteos y agregados decimales en la misma transacción. El cargador de
reemplazo anterior se bloquea cuando existe el nuevo puntero.

`dw.etl_gold_current` se confirma junto con los datos y el registro de
auditoría. Después del commit se escribe el recibo y se confirma DynamoDB. Si
esa segunda fase se interrumpe, un nuevo intento con la misma huella puede
recuperar el recibo del puntero y cerrar DynamoDB sin cargar datos otra vez.
Si llega otra huella mientras los predecesores difieren, se detiene. El API
lee el estado que PostgreSQL ha confirmado, por lo que puede observar la nueva
generación antes de que DynamoDB la registre. El reintento puede requerir
esperar al vencimiento del lease.

El benchmark anterior midió 567,12 MiB iniciales y 595,70 MiB en su pico
incremental. Esas cifras no miden este cargador ni el almacenamiento facturado
por Neon. Confirmar espacio para la mayor tabla temporal, MVCC e índices y
medir CU-h con el límite de 1 GB y 100 CU-h/mes indicado para el proyecto. El
bootstrap evita reescribir un DW existente sin una estrategia de migración.

## Resultados observados

| Comprobación | Resultado |
| --- | --- |
| Ruff lint y formato, Git whitespace, sintaxis del script | Aprobados |
| Pytest en el entorno de desarrollo | 592 aprobadas en 4,67 s, 67 omitidas |
| Pruebas unitarias de API agrupadas | 158 aprobadas en 1,11 s |
| Casos nuevos de inventarios y publicación simulada | 10 aprobados en 0,39 s |
| Artefactos Glue | Dos compilaciones idénticas, importaciones desde ZIP y cierre de ambos entrypoints verificados |
| Integración física en Docker | 1 aprobada en 198,30 s con `--with-integration` |

Las omisiones incluyen pruebas Spark, la integración que requiere el
PostgreSQL aislado y las comprobaciones estáticas que requieren Terraform.
La recuperación aprobada por el simulador recreó el recibo de un commit
previo y finalizó DynamoDB con el nuevo propietario sin repetir la carga.
También se rechazaron archivos alterados y colisiones de manifiesto con
distinto contenido. La corrida física verificó dos generaciones en PostgreSQL, nueve respuestas
HTTP 200 por el handler, ventas de COP 50.000,00 y 50.000,02, conciliación
independiente de los tres totales en la segunda generación, claves sustitutas
estables, replay idempotente y rechazo del replay antiguo. La prueba física
no induce un fallo de escritura para demostrar rollback. DynamoDB fue
simulado. [Evidencia verificada](../evidence/phase2-physical-integration.json).

| Artefacto | SHA-256 local |
| --- | --- |
| `ceiba_phase2_lib.zip` | `66b4eff04f1f22cdad788140ceb1265eee34a3a5364a3e1472cf18e7dab09b49` |
| `ceiba_silver_job.py` | `e4446e07773fd3c77b03ec383bd852baf8e078f98b7c69e754be427f8022b2ec` |
| `ceiba_gold_job.py` | `ff1bd59ce94b868311814a01a354d5b550245f5b196494002ffbd4715dd64cd6` |

## Reproducir en WSL

Python 3.11 y la instalación existente de `uv` bastan para las comprobaciones
sin servicios:

```bash
export UV_CACHE_DIR=/tmp/ceiba-uv
uv run --offline --no-sync ruff check .
uv run --offline --no-sync ruff format --check .
uv run --offline --no-sync pytest -q
git diff --check
```

Para empaquetar sin escribir en el repositorio:

```bash
artifacts=$(mktemp -d /tmp/ceiba-glue-bundles.XXXXXX)
uv run --offline --no-sync python scripts/build_phase2_glue_bundles.py \
  --output-dir "$artifacts/a"
uv run --offline --no-sync python scripts/build_phase2_glue_bundles.py \
  --output-dir "$artifacts/b"
diff -qr "$artifacts/a" "$artifacts/b"
sha256sum "$artifacts/a/"*
```

Se generan `ceiba_silver_job.py`, `ceiba_gold_job.py` y
`ceiba_phase2_lib.zip`. El runtime Glue aporta boto3, Spark y Glue. Gold
requiere adicionalmente `psycopg[binary]==3.3.9`, versión de `uv.lock`.
Los wheels del runtime Glue deben prepararse y verificarse para su plataforma
antes del despliegue. El ZIP empaqueta código Python y contratos, y su
importación local fue comprobada desde fuera del checkout.

La prueba integral sintética está en `tests/integration/test_phase2_local.py`.
El siguiente bloque usa las imágenes Docker locales y crea un PostgreSQL 17
independiente. La red está desactivada en ambos contenedores. El socket Unix
compartido evita ocupar un puerto y mantiene las bases existentes fuera de la
prueba. El script conserva su contenedor PostgreSQL detenido y el registro
de la prueba. La autenticación local sintética se limita al directorio
privado de ese intento.

```bash
cd /home/juanc/proyectos/ceiba-retail-lakehouse
sudo -v && bash scripts/test_phase2_glue_local.sh
```

El test valida la salida Silver sintética, dos generaciones Gold, el replay,
las claves sustitutas, las sumas independientes de factura, líneas y pagos,
y las nueve rutas a través del handler real con conexión local de solo
lectura. La prueba de recuperación sin recarga usa un simulador de
PostgreSQL y DynamoDB. Esta prueba integral no cubre controles Bronze en AWS
ni seguridad efectiva de los roles de Neon.

## Criterios de entrega

- **2 de diciembre.** Revisar los commits y ejecutar la prueba integral una
  vez disponible el entorno local. Antes de una publicación con datos reales,
  Josué debe entregar las referencias exactas publicadas de Bronze 01/02 y
  el inventario histórico. El equipo debe aprobar la semántica temporal, los
  estados financieros y el documento de exclusiones o su lista vacía.
- **9 de diciembre.** Acordar y validar el invocador, la integración Step
  Functions, los roles y permisos efectivos, la retención y la inmutabilidad
  del staging distribuido. Revisar el bootstrap o migración del destino,
  presupuesto, dependencias, capacidad Neon y el procedimiento final para
  el lote reservado y el cierre de infraestructura.

Los scripts Glue permanecen cerrados antes de crear clientes externos. El
invocador revisado debe construir el control y sus predecesores con evidencia
persistida, verificar la aprobación, administrar credenciales en su
responsabilidad y llamar a `execute` en cada etapa. Se requiere aislamiento
efectivo de DynamoDB por namespace, permisos para el committer de Spark y
garantía de estabilidad de los objetos durante las acciones perezosas. Los
chequeos antes y después de Spark no acreditan esa propiedad por sí solos.
