# D23.1 · Gold físico y Athena

## Contrato de almacenamiento

Cada publicación ordinaria conserva ocho dimensiones y cuatro hechos como
Parquet Snappy en `gold/runs/execution_id=<id>/data/<tabla>/part-00000000.parquet`.
El manifiesto oficial `_published.json` queda al nivel de la ejecución. La
versión 2.0.0 del manifiesto conserva los campos de la versión 1.0.0 y añade
esquemas Spark, conteos, versiones, ETag, tamaño y el vínculo a la versión
exacta de Silver por tabla.

Se reutiliza el resultado de las transformaciones de Gold. Spark escribe en
`artifacts/temp/gold/output/`, y el driver copia cada parte exacta con un
PUT condicional `If-None-Match: *`, checksum SHA-256 y SSE-S3. Se usa un
archivo temporal del driver por parte. El límite es 5 GB por parte con un
máximo de 250 000 filas por archivo. Se verifica el inventario y se relee
todo el conjunto antes de cargar el DW diferencial. El manifiesto oficial
solo incluye el prefijo final, con sus versiones actuales y exactas.

El Parquet conserva claves de negocio. Facturas usan tienda, prefijo y
número. Las ventas y los pagos añaden línea y secuencia, respectivamente.
El cliente se enlaza usando su hash HMAC. Los identificadores de calendario
y minuto son deterministas. PostgreSQL conserva sus claves sustitutas
IDENTITY y usa su propio mapeo al resolver las relaciones de S3.

Se verifican esquemas, cardinalidad y contenido completo del Parquet
releído. El DW comprueba la unicidad de claves, la cardinalidad después de
resolver referencias, las restricciones relacionales y la equivalencia
de cada fila proyectada. Se cotejan sumas y conteos no nulos de importes
y cantidades con aritmética decimal, por hecho. La verificación de
familias en Silver se conserva. Consultas que crucen ventas y pagos
deben agregarlos por separado antes de unirlos.

## Recuperación

| Punto de fallo | Reintento |
| --- | --- |
| Escritura parcial o transacción abortada | Reclamar un ID nuevo bajo el protocolo de lease y fencing. Las rutas huérfanas quedan sin manifiesto publicado. |
| Resultado incierto de commit | El puntero PostgreSQL determina si se debe reconstruir el candidato o recuperar el comprobante de la ejecución que hizo commit. |
| Commit confirmado, manifiesto ausente | Verificar versiones e inventario del comprobante, guardar el manifiesto con creación condicional y completar DynamoDB. |
| Manifiesto existente, actualización de DynamoDB pendiente | Reusar y cotejar el manifiesto exacto y su contenido. Completar con el fencing vigente. |
| DynamoDB ya completó | Verificar la relación con PostgreSQL, el manifiesto exacto y su inventario si es v2. El lector conserva compatibilidad con v1. |

El advisory lock de PostgreSQL protege la carga, la transacción une los
datos con el comprobante y `CURRENT` avanza después de verificar la publicación
física. S3, PostgreSQL y DynamoDB tienen transacciones independientes. Durante
una falla entre sistemas, PostgreSQL puede estar adelante de DynamoDB. El
recuperador usa el comprobante auténtico en PostgreSQL.

## Activación autorizada en us-east-2

1. Acordar el contrato y el orden de despliegue entre infraestructura y datos.
   Tras aprobar una revisión de Git, empaquetarla con
   `scripts/build_gold_release.py --revision <sha> --wheelhouse <ruta> --output-dir <ruta>`
   usando el wheelhouse verificado. Preparar `gold_bundle` con la revisión y
   los cuatro archivos, incluyendo `release.json`. Para cada uno registrar
   `size_bytes` y el SHA-256 binario en base64 como `checksum_sha256`.
   Mantener el `gold_bundle` activo (omitirlo si es D22) y su
   `gold_release` con las versiones verificadas. Con
   `gold_operations_enabled=true`, agregar `gold_candidate_revision`
   para proteger la entrega antes de cargar artefactos. El plan debe
   conservar el job, rol, política de ejecución y grupos de logs de Gold.
   Conservar los overrides operativos de API, Silver y Bronze. Aplicar
   los cambios solo con autorización.
2. El publicador carga los cuatro artefactos en
   `artifacts/gold/<sha>/` con creación condicional, checksum y SSE-S3.
   Seleccionar el nuevo `gold_bundle`, retirar `gold_candidate_revision`,
   registrar los VersionId en `gold_release.artifact_versions` y conservar
   las versiones aprobadas de HMAC, de la conexión DW y `timestamp_basis`.
   Verificar que el plan actualiza el job en sitio. Las rutas D22 conservan
   sus protecciones S3. La configuración Silver sigue
   apuntando a la publicación verificada del avance 2.
3. Para el backfill, capturar el `output_manifest` exacto de Gold
   generación 1 de DynamoDB. Comparar el comprobante con PostgreSQL y usar
   el mismo Silver, HMAC y base de timestamps. El aprobador crea el JSON
   D22 de aprobación usando la nueva revisión, un `execution_id` nuevo,
   `expected_generation=0`, `expected_predecessor=null`, y añade el
   objeto `backfill` con `manifest_key`, `manifest_version_id` y
   `manifest_sha256` de **Gold oficial**. La identidad dentro del JSON
   se calcula con `build_identity` a partir de la configuración protegida
   del job. Subir el documento canónico al prefijo de aprobaciones Gold
   de la revisión usando los argumentos S3 `--expected-bucket-owner`,
   `--if-none-match '*'`, `--checksum-sha256` y
   `--server-side-encryption AES256`. El invocador inicia el job con
   `--execution_id`, `--approval_version_id` y `--approval_sha256`,
   tras comprobar la configuración, las versiones y que no haya un job
   activo. El CLI D22 conserva su flujo original. Para D23, el invocador
   presenta el documento nuevo aprobado al entrypoint Gold.
4. El backfill toma el advisory lock, valida Gold y Silver actuales y
   comprueba todas las filas en tablas temporales, sin DML comercial ni
   cambios al recibo, auditoría o punteros. Publica `_physical_v1.json`
   junto a la publicación histórica, con el VersionId y digest de la
   publicación oficial. El contenido Parquet queda bajo el ID nuevo.
   Recuperar la referencia complementaria mediante HEAD del objeto
   exacto y guardar su VersionId y el SHA-256 de la metadata como evidencia.
   Si se pierde el resultado de la escritura complementaria, una nueva
   aprobación puede reintentar contra el mismo Gold. El backfill verifica
   y reutiliza el manifiesto existente. Un fallo anterior al complemento
   requiere un ID de ejecución nuevo. Ejecutar durante una ventana con
   Silver estable. El job verifica ambos punteros antes y después de la
   publicación del complemento.
5. Ejecutar la vista previa y revisar los 29 esquemas, ubicaciones y
   cantidades. Cada archivo de referencia contiene solo `manifest_key`,
   `manifest_version_id` y `manifest_sha256`. En Gold v2 omitir el
   argumento complementario.

   ```bash
   uv run python -m scripts.catalog_silver_gold_athena \
     --bucket "$CEIBA_BUCKET" --bucket-owner "$CEIBA_BUCKET_OWNER" \
     --silver-control-table "$CEIBA_SILVER_CONTROL" \
     --gold-control-table "$CEIBA_GOLD_CONTROL" \
     --silver-reference silver-ref.json --gold-reference gold-ref.json \
     --backfill-reference physical-ref.json
   ```

6. Agregar los dos prefijos `sealed_paths` de la vista previa a
   `athena_sealed_paths`, conservando los sellos históricos. Aplicar
   únicamente con autorización. El script comprueba que la política
   efectiva del bucket deniegue escrituras y borrados en ambos prefijos
   antes de crear metadatos. Athena resuelve archivos actuales por
   ubicación, por lo que el sello impide también añadir archivos. Luego
   repetir el comando con `--apply`. La base `ceiba_analitica_<hash>`
   identifica de manera determinista el juego de referencias. La
   publicación queda en `staging` hasta que las 29 definiciones y los
   inventarios coincidan. Si hay una falla parcial, repetir la misma orden
   para completar el catálogo. Un conflicto de definición requiere
   revisión. Los consumidores deben usar únicamente bases con
   `ceiba_status=ready`. Mantener estables los punteros durante la
   activación. La comprobación de punteros y el cambio de metadatos Glue
   son operaciones independientes.
7. En un workgroup autorizado de Athena engine v3, reconciliar conteos con
   la vista previa y totales monetarios con Neon, usando consultas
   agregadas y sin mostrar datos personales. Conservar los identificadores
   de consulta y bytes escaneados. El flujo ordinario subsiguiente
   requiere una referencia Silver posterior autorizada y acotada en IAM y
   en la configuración del job. El alcance actual incluye Silver del
   avance 2 y el backfill.

## Permisos y consumo

El rol Gold tiene escritura condicional en su inventario final y en los
dos comprobantes, y lectura versionada para recuperar la ejecución que
hizo commit. Los permisos de escritura Spark con operaciones multipart
y los permisos temporales quedan en el área temporal. Se conserva el
VersionId fijo del manifiesto Silver y la lectura de sus Parquet por
versión. El sello de cada ubicación catalogada es explícito.

Para catalogar, usar un principal autorizado de la cuenta con lectura del
bucket y su política, lectura de objetos actuales y versionados y LIST
en los prefijos exactos, y lectura transaccional de las dos tablas de
control. Para `--apply` añadir `glue:CreateDatabase`,
`glue:GetDatabase`, `glue:CreateTable`, `glue:GetTables` y
`glue:UpdateDatabase` sobre el catálogo, la base resultante y sus tablas.
El script crea metadatos con permisos de tabla predeterminados vacíos.
Gestionar por separado los permisos de consulta y los datos personales
de Silver. La ejecución Gold carece de permisos para modificar el
catálogo.

A cuatro G.1X durante 30 minutos el job usa hasta 2 DPU-h, equivalente a
USD 0,88 por intento con la tarifa de referencia de USD 0,44/DPU-h.
Dos intentos al límite representan USD 1,76 antes de almacenamiento,
solicitudes y consultas. Verificar saldo sobre el tope del proyecto de
USD 20 antes de autorizar. [Precios de AWS Glue](https://aws.amazon.com/glue/pricing/).

El registro crea 29 tablas mediante el API Glue y no ejecuta consultas
Athena. Como escenario de validación, 29 conteos con 10 MB facturados
cada uno costarían aproximadamente USD 0,00145 a USD 5/TB. Un escaneo
adicional de 1 GB costaría aproximadamente USD 0,005. S3 factura el
Parquet final, temporales, versiones y solicitudes según bytes y
operaciones reales. Los tamaños están en el manifiesto final y el volumen
temporal debe medirse en Glue. [Precios de Athena](https://aws.amazon.com/athena/pricing/),
[precios de S3](https://aws.amazon.com/s3/pricing/).
