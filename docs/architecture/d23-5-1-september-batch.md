# D23.5.1 · Compatibilidad local de septiembre de 2026

El lote `lote_03` se habilita durante la sustentación. El contrato
[September Landing v2](../../pipelines/ingestion/schemas/september_landing_contract.json)
declara el periodo, los siete nombres exactos, sus encabezados ordenados y el
mapeo a [la estructura operacional Bronze](../../pipelines/bronze/historical_schema.json).
El SHA-256 del contrato efectivo incorpora ambos documentos para las siete
fuentes. Julio y agosto siguen usando su contrato v1 con inventario, tamaños,
conteos y SHA-256 publicados.

## Confirmación y autorización en la sustentación

1. Confirme con el custodio del export la codificación y el BOM, los separadores,
   el orden día/mes/año, el formato de reloj y de timestamp, los offsets, los
   literales nulos y los booleanos. Use una muestra autorizada y consulte las
   convenciones del sistema emisor. Evite registrar valores comerciales o
   personales en el reporte. Configure estos valores explícitamente en un JSON
   operativo fuera del repositorio. El ejemplo siguiente es sintético.
2. Ejecute el CLI de Landing con `--batch lote_03 --data-dir RUTA_AUTORIZADA
   --enable-september --september-profile PERFIL.json` para obtener `CAPTURED`.
   El inventario debe tener exactamente los siete archivos bajo
   `RUTA_AUTORIZADA/lotes/lote_03`. La captura emite la identidad, formatos,
   tamaños, SHA-256 y conteos de filas CSV por archivo, más el fingerprint y un
   documento candidato de autorización. Antes de emitirlo prueba la conversión
   de los campos con el perfil. Un error indica el archivo y, en conversiones
   de valores, la tabla y columna afectadas. Corrija el perfil confirmado y
   repita la captura; los mensajes no incluyen los valores originales.
3. Un aprobador distinto del ejecutor revisa el origen y los metadatos. Confirma
   con el responsable financiero que `VR_BRUTO` representa el importe previo
   a descuentos e IVA. Contrasta los componentes y las convenciones de
   redondeo con el detalle, los pagos y el origen emisor, incluidos cambios de
   estado. La relación comprobada por Silver para las familias de septiembre
   seleccionadas es `subtotal - descuento + iva = total`, además de las
   conciliaciones existentes de total contra la suma de detalles y contra la
   suma de pagos por separado. La igualdad aritmética sola no prueba la
   equivalencia semántica. Si difieren los formatos o la semántica, suspenda la
   aprobación del lote hasta resolver la diferencia.
4. Registre fuera del repositorio el documento aprobado en JSON canónico
   UTF-8 y su SHA-256. El CLI emite `authorization_candidate` como JSON
   legible y `candidate_sha256` como hash de su serialización canónica
   (`canonical_json` en el código). Entregue el digest aprobado al ejecutor por
   la vía de aprobación. Repita la inspección sin `--execute`, agregando
   `--september-approval-sha256 SHA256_APROBADO`. Solo devuelve `VALIDATED`
   cuando los metadatos medidos coinciden con la identidad aprobada. La captura
   y la verificación son operaciones separadas.
5. En la operación autorizada en clase, use esa misma referencia para ejecutar
   Landing con `--execute --bucket BUCKET_AUTORIZADO`. El manifiesto conserva
   `contract_sha256`, el perfil, `authorization_sha256`, el fingerprint,
   `ingested_at` UTC, la fecha de negocio y cada llave, VersionId, tamaño,
   conteo y SHA-256. Landing verifica el checksum de las escrituras
   create-only. Bronze coteja control `PUBLISHED`, lee las versiones
   exactas, recomputa hashes y conteos, y valida el perfil y los valores.
   Silver verifica a su vez la versión y el hash del manifiesto Landing
   enlazado en Bronze y deriva los siete conteos de esa versión aprobada.

### Perfil regional sintético

```json
{
  "encoding": "CP1252",
  "decimal_separator": ",",
  "grouping_separator": ".",
  "date_format": "%d/%m/%Y",
  "time_format": "%H:%M:%S",
  "schedule_time_format": "%H:%M",
  "timestamp_date_format": "%Y-%m-%d",
  "timestamp_time_format": "%H:%M:%S",
  "timestamp_separator": "T",
  "invoice_offset": "optional",
  "timestamp_offset": "optional",
  "offset_format": "colon_or_z",
  "null_tokens": ["", "NULL"],
  "true_tokens": ["SÍ"],
  "false_tokens": ["NO"],
  "gross_mapping": "approved_subtotal_before_discount_and_tax"
}
```

- Los encodings disponibles son `UTF-8`, `UTF-8-SIG` (BOM requerido),
  `CP1252` e `ISO-8859-1`. El delimitador es siempre `;`. Las comillas
  dobles siguen la gramática CSV. Encabezados, orden y campos por registro
  deben coincidir exactamente. Cada archivo admite hasta 512 MiB.
- Cada familia temporal usa un formato explícito del registro de opciones
  [del perfil](../../pipelines/ingestion/september_contract.py). Los offsets
  pueden ser obligatorios, opcionales o prohibidos. El formato es
  `±HH:MM` o `±HHMM` según perfil y ambos aceptan `Z`. Los valores sin
  offset se interpretan en `America/Bogota` y los timestamps se normalizan
  a UTC. Una hora local ambigua o inexistente requiere un offset explícito.
  Los horarios de tiendas son horas de pared sin offset.
- Los decimales usan signo opcional, dígitos ASCII, un separador decimal y
  agrupación opcional en bloques de tres si fue autorizada. El separador
  de agrupación vacío la desactiva. Se rechazan exponentes, agrupación
  irregular y precisión o escala fuera del esquema, incluido un exceso de
  ceros decimales. El parser usa `Decimal`. Las listas de tokens son exactas,
  ordenadas y disjuntas. No se infieren codificación, fechas, nulos ni booleanos.
- Los campos operacionales de texto conservan los ceros iniciales. Esto
  incluye tienda, SKU, prefijo, documento y autorización. Factura, línea,
  secuencia y número de caja son numéricos en el esquema operacional. Sus
  ceros de presentación permanecen en el CSV inmutable de Landing y la llave
  Bronze usa el valor numérico establecido por el esquema.
- Bronze conserva el hash del payload tipado, fuente, lote, origen y fecha
  de ingesta. Las novedades pueden tener solo encabezados si así lo confirma
  el inventario aprobado. Se produce una fuente Bronze por archivo, incluidos
  los reportes de inventario y conteo para fuentes vacías.

## Silver y Gold

El contrato `silver-input` v1 exige histórico, 01 y 02. La versión 2 exige
esos mismos orígenes más 03, las cuatro referencias versionadas exactas,
la autorización de cuarentena ya existente y `september_approval_sha256`.
El manifiesto de entrada completo queda vinculado a la identidad y aprobación
de la ejecución Silver. La consolidación usa las cuatro tablas de julio y
agosto y las siete de septiembre. Silver conserva 14 tablas operacionales y
tres catálogos.

- Las llaves y tipos son los del contrato operacional. Se resuelve primero
  tienda. Para tienda, cliente y factura gana el `updated_at` más reciente,
  aun cuando venga de un lote anterior. La precedencia histórico < 01 < 02 <
  03 elige entre copias idénticas elegibles. Un empate de fecha con payloads
  distintos pasa por la detección de conflictos existente.
- Para caja, el lote de mayor precedencia reemplaza por
  `cod_tienda + num_caja`. Payloads distintos dentro del lote ganador
  bloquean la publicación. Los registros reemplazados quedan en el diagnóstico.
- Para horario se conserva `cod_tienda + dia_semana + vigente_desde` y el
  intervalo de fechas es inclusivo, con fin nulo abierto. Se rechaza fin
  anterior al inicio, día fuera de 1–7, un par de horas incompleto y apertura
  igual al cierre en horarios de menos de 24 horas. Un cierre anterior a
  apertura indica operación nocturna hasta el día siguiente. Las superposiciones
  de vigencia se comprueban por tienda y día de apertura si participa
  septiembre. Un cierre explícito de septiembre puede completar una vigencia
  histórica abierta con la misma llave, horas y bandera `es_24h`. Otros
  cambios contradictorios de la misma llave siguen la política de conflictos.
- Se comprueban las referencias de los candidatos de septiembre a los maestros
  y catálogos ya consolidados. Los nulos permitidos quedan sujetos al contrato.
  Una referencia parcial de cliente es inválida. Las reglas preexistentes
  seleccionan las familias completas de la misma versión y lote, conservan
  cambios de estado y diagnostican duplicados, conflictos y conciliaciones.
  La autorización de cuarentena sigue separada y con los límites existentes.

Gold usa el contrato Silver de 17 tablas y genera las mismas ocho dimensiones
y cuatro hechos. Los timestamps de 03 se convierten de UTC a Bogotá al
derivar la fecha y minuto de venta. Las metas siguen enlazándose por código
de tienda. El código `BOG025` del catálogo no prueba que la tienda esté en el
archivo original. Solo se materializa su meta cuando existe una tienda
consolidada con esa llave. El cargador diferencial resuelve llaves naturales y
actualiza por separado de la inserción de nuevas llaves. Los contratos de
Parquet, conciliación, recibos, fencing y generaciones son los existentes.

## IAM y orquestación para la próxima intervención

- En `infrastructure/modules/security/bronze-incremental.tf`, habilitar
  `s3:GetObjectVersion` para los siete nombres bajo
  `landing/incremental/lote=03/` y para
  `artifacts/manifests/incremental/lote=03/_published.json`. Extender las
  claves de partición DynamoDB exclusivamente con `lote_03` en las dos tablas
  de control correspondientes, con las condiciones `LeadingKeys` existentes.
  Derivar los siete nombres exactos del contrato. Para el ejecutor de Landing,
  acotar las escrituras condicionales y la verificación a esas mismas llaves
  y al registro `lote_03` del control Landing. La captura local usa permisos
  del sistema de archivos.
- En `infrastructure/locals.tf` y las validaciones asociadas de
  `infrastructure/variables.tf` y del módulo de seguridad, agregar
  `bronze/incremental/lote=03/runs`. Derivar pares lote/fuente del contrato
  de cada lote y dar acceso a `fuente=cliente`, `factura`, `detalle_factura`,
  `pago_factura`, `tienda`, `caja` y `horario_tienda` solo para 03. Conservar
  el patrón de 32 caracteres del run, los probes de ancestros con delimitador
  y MaxKeys, el prefijo temporal y el manifiesto inmediato por run.
  Proteger las versiones de script y ZIP en
  `infrastructure/bronze-incremental.auto.tfvars` con la revisión aprobada
  que empaquete el parser y contrato nuevos.
- En `infrastructure/silver-gold-iam.tf`, admitir `GetItem` para la clave
  Bronze de `lote_03`. Agregar únicamente el run Bronze 03 verificado, sus
  siete prefijos Parquet, su manifiesto y sus VersionId como permita la política.
  Habilitar lectura versionada del manifiesto Landing 03 enlazado (sin dar a
  Silver permiso sobre los CSV) y el staging de `lote=03` con las mismas
  restricciones de ejecución. Gold requiere permiso para la nueva referencia
  Silver aprobada y sus Parquet, con `s3:VersionId` para el manifiesto.
- La ingesta es un script Python y no hay Lambda de ingesta desplegada.
  Step Functions recibe el resultado de la publicación Landing o de un
  futuro ejecutor autorizado. El contrato de paso a Bronze incluye bucket,
  `lote_03`, manifiesto Landing `key/VersionId/SHA-256`,
  `--september-approval-sha256` y las dos tablas de control diferenciadas.
  En reintentos, resolver referencias desde los controles `PUBLISHED` y
  cotejar sus versiones, en lugar de buscar objetos por último timestamp.
- Tras Bronze, un aprobador verifica sus controles y compone `silver-input`
  v2 con las referencias de histórico, 01, 02 y 03. Paso a Silver con la
  referencia del input (`--input_manifest_key`, `--input_manifest_version_id`,
  `--input_manifest_sha256`), `--execution_id` y los argumentos protegidos de
  `pipelines/silver/invoker.py`, incluidos `--approval_version_id` y
  `--approval_sha256`. Tras Silver, cotejar su `CURRENT` contra el RUN
  publicado y pasar el manifiesto exacto como referencia de entrada a Gold.
  `pipelines/gold/invoker.py` continúa
  exigiendo la aprobación persistida por intento con revisión, identidad,
  generación anterior esperada y versiones de secretos, además de
  `timestamp_basis=utc` para las fuentes oficiales. Verificar el recibo
  comprometido antes de dar por terminada la ejecución. El iniciador
  consume referencias aprobadas y el aprobador sigue siendo independiente.

Los dos fallos de pruebas preexistentes de `tests/unit/test_gold_glue_job.py`
se reproducen en `2aab01d`. Ambos fixtures intentan sustituir
`pipelines.gold.glue_job.verify_approval`, atributo ausente en el entry point
D23 que invoca `verify_invocation`. Las comprobaciones de aprobación y los
entry points de Silver y Gold quedan sujetos a su contrato vigente.

## Evidencia local

- Spark 3.5.4 completó 52 casos en la corrida conjunta del lote sintético,
  Bronze distribuido de 01/02 y lectura Silver de Parquet. El caso dirigido
  de reintento Bronze 03 completó una prueba y la transición histórica de
  hora de Bogotá completó una prueba de parser por separado.
- Los contratos y jobs dirigidos reportaron 357 casos aprobados y los dos
  fallos preexistentes indicados arriba. En el commit base, la suite de
  Gold Glue reportó dos casos aprobados y esos mismos dos fallos. Las
  pruebas adicionales de identidad, recibos y publicaciones reportaron
  34 aprobadas.
- Ruff lint, formato y `git diff --check` quedaron limpios. Se verificó
  la importación del contrato en los ZIP locales de Bronze y Phase 2, y
  del contrato v1 en el ZIP Silver construido desde la base publicada.
- La prueba Gold con Spark verificó la nueva tienda, su horario, el
  enlace de su meta y la fecha/minuto de Bogotá. La asignación de claves
  sustitutas se revisó en el cargador diferencial existente. Esta
  intervención se ejecutó sin servidor PostgreSQL aislado ni acceso a
  servicios oficiales.

## Archivos de D23.5.1

- `pipelines/ingestion/` incluye `ingest_incremental.py`,
  `incremental_source.py`, `incremental_publication.py`,
  `september_contract.py` y `schemas/september_landing_contract.json`.
- `pipelines/bronze/` incluye `lote_03.py` y los módulos
  `incremental_control.py`, `incremental_distributed.py`,
  `incremental_job.py`, `incremental_manifest.py`, `incremental_reader.py`
  e `incremental_writer.py`.
- `pipelines/silver/` incluye `bronze_reader.py`, `consolidation.py`,
  `contracts.py`, `cross_batch.py`, `deduplication.py`,
  `distributed_execution.py`, `input_contract.py`, `materialization.py`,
  `output_validation.py`, `parquet_reader.py`, `pipeline.py`,
  `publication.py`, `september_quality.py` y `validation.py`.
- Gold modifica `pipelines/gold/facts.py`. Los paquetes se preparan en
  `scripts/build_bronze_incremental_glue_bundle.py`,
  `scripts/build_phase2_glue_bundles.py`, `scripts/build_silver_release.py`
  y `scripts/build_gold_release.py`.
- Las pruebas se concentran en `tests/integration/test_september_incremental.py`,
  `tests/unit/test_silver_contracts.py` y `tests/unit/test_silver_input_contract.py`.
  La documentación incluye este procedimiento y `PROJECT_STATUS.md`.
