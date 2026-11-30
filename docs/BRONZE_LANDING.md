# Bronze desde Landing oficial — Avance 1

## Contrato y alcance

`pipelines/bronze/landing.py` lee exclusivamente las rutas CSV del contrato
`pipelines/ingestion/schemas/landing_contract.json` v1.0.0. El inventario es
14 tablas históricas (3.872.362 filas) y tres catálogos (285 filas), para 17
fuentes y 3.872.647 filas esperadas. Estos números son criterios del handoff de
Landing, no un resultado de Bronze en AWS. La evidencia de origen está en
`docs/ingestion/landing-handoff.md`.

El identificador de lote se toma del contrato: `historical` para las 14 tablas
y `catalogs` para DIVIPOLA, festivos y metas. Los archivos CSV de Landing
siguen inmutables. No se hacen extracciones de Neon ni conversiones XLSX en
este flujo. Lote 03, Silver y Gold quedan fuera del primer avance.

## Transformación

La lectura usa el esquema de columnas ordenadas, UTF-8, encabezado, coma,
comillas dobles, `\N` como nulo, sin inferencia de tipos y modo `FAILFAST`.
La comparación de encabezados impide procesar una estructura distinta. Cada
fuente debe tener exactamente el conteo del contrato.

Las 14 tablas reutilizan `historical.type_source` y el DDL inspeccionado en
`historical_schema.json`. Se rechazan valores inválidos, desbordamientos y
fracciones que redondearían importes. Los importes tipados quedan en
`DecimalType`, sin usar `float`. Spark se configura en UTC: un timestamp
extraído en `America/Bogota` con offset `-05` conserva su instante al
convertirse. La agrupación por hora local corresponde a una etapa posterior.

Los tres catálogos conservan las columnas y tipos `string` del contrato de
Landing. Esto mantiene códigos DANE con ceros a la izquierda, las 24 columnas
mensuales de metas y sus valores monetarios textuales sin pérdida. La
interpretación decimal de las metas se definirá con el contrato analítico;
Bronze no los convierte a punto flotante ni elimina la fila `BOG025`.

Cada fila mantiene cinco columnas técnicas: `_origen`, `_fuente`, `_lote`,
`_fecha_ingesta` y `_hash_registro`. La fecha es la partición de Landing; el
hash SHA-256 se calcula sobre el JSON de valores de origen en orden de esquema,
después de las conversiones del histórico. Bronze no deduplica registros.

## Publicación S3 e idempotencia

El job recibe `--bucket` y opcionalmente `--source`. La salida es
`s3://<bucket>/bronze/fuente=<fuente>/lote=<batch_id>/` en Parquet. Antes de
leer verifica el checksum SHA-256 que S3 conserva del upload oficial. Tras
escribir, relee el Parquet, compara filas y verifica que el checksum de Landing
no cambió. Publica `_published.json` como último paso. Glue 5.0 incluye una
versión de `botocore` que rechaza `IfNoneMatch` en `put_object`; la publicación
se serializa con `max_concurrent_runs=1` y comprueba antes si existe el marcador.
El manifiesto guarda versión del contrato, checksum del
origen, fuente, lote, conteo y ubicación de Parquet. Un reintento idéntico
devuelve `already_processed`; un origen o contrato diferente falla sin
sobrescribir lo publicado.

No se usa `rename` para S3. Si falla una escritura o verificación antes del
manifiesto, la partición puede quedar incompleta; no se considera publicada.
Un prefijo con objetos y sin marcador bloquea el reintento normal. Tras revisar
la causa, `--resume-existing --source <fuente>` compara esquema y filas en ambas
direcciones contra la transformación actual, además del conteo y checksum de
Landing, antes de publicar. No borra ni sobrescribe Parquet. Los consumidores
deben exigir `_published.json` y no consultar una partición incompleta. El
crawler y la política de lectura de Bronze deben acordarse con Josue.

## Pruebas realizadas y pendientes

El contenedor local fijado de Glue 5.0 ejecuta pruebas sintéticas sin red
para el contrato de 17 fuentes, CSV, nulos, decimales, timestamp con offset de
Bogotá, tres catálogos, metadatos y publicación S3 simulada. La simulación
comprueba el manifiesto y la idempotencia, sin escribir AWS.

Verificación inicial del 29 de noviembre: `uv run ruff check .` y
`uv run ruff format --check .` pasaron; `uv run pytest` obtuvo 2 aprobadas y
2 módulos Spark omitidos en Windows; `scripts/run_glue_local.ps1 -Mode test`
obtuvo 19 aprobadas. Después de agregar el paquete y la conciliación de
manifiestos, las pruebas locales llegaron a 4 aprobadas en Windows y 23 en la
imagen Glue 5.0. Tras las correcciones del piloto, los controles actuales son
8 aprobadas y 2 módulos Spark omitidos en Windows, y 31 aprobadas en Glue 5.0.

El empaquetado reproducible y el procedimiento coordinado de despliegue están
en `docs/BRONZE_GLUE_HANDOFF.md`. La reconciliación posterior de manifiestos
se realiza con `scripts/reconcile_bronze_publication.py`; no equivale a una
lectura independiente de todos los registros Parquet.

El piloto AWS del 29 de noviembre, run
`jr_ad312126bb3bb0e05f12138b4959baec13f042f8197c7f7ce32c510a554e5b41`,
terminó `Failed` tras 1 min 21 s: la comprobación de filas y checksum alcanzó
la llamada a `put_object`, pero `botocore` rechazó `IfNoneMatch`. S3 contiene
un Parquet de `canal_venta` sin `_published.json` en ese momento. También hubo
avisos `cloudwatch:PutMetricData` denegado, ajenos a la excepción fatal, para
informar a Josue.

El reintento `jr_337a558441c70963eb6c995520e5c28e5d9e575bc6f7ccfee9303c82fde5921b`
también terminó `Failed`: la comparación estricta de `StructType` detectó
`nullable` distinto en `_origen`, `_fuente` y `_lote` al releer Parquet.
Se descargaron únicamente los cuatro registros de `canal_venta` para comparar
en Glue 5.0 local: ambos esquemas tienen los mismos nombres y tipos, ambos
conteos fueron 4 y `exceptAll` dio 0 filas en ambas direcciones. El código
ahora compara nombres y tipos, además de todas las filas, para la recuperación.
El tercer run recuperó el piloto y el run `all` publicó las 17 fuentes.
Los 17 manifiestos suman 3.872.647 filas; Athena confirmó físicamente ese
total con una consulta por tabla. Los run IDs, conteos y consultas están en
`docs/BRONZE_AWS_EVIDENCE.md` y `docs/evidence/bronze_athena_20261130.json`.
El empaquetado del job incluye `historical.py`, `historical_schema.json` y
`landing_contract.json` junto con `landing.py`.
