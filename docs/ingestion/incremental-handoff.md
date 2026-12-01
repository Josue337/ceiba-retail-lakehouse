# Handoff de Landing incremental a Bronze

Destinatario: Juan David Guzman Perez. Responsable del procesamiento Bronze,
Silver y Gold. Josue mantiene la ingesta Landing y la operación cloud.

## Estado entregado

El cierre de publicación de los lotes 01 y 02 el 1 de diciembre de 2026 fue
reportado por el operador. El reporte de evidencia está en
`docs/evidence/incremental-landing-validation.json`. La actualización
documental no consultó AWS.

| Lote | Periodo | Raíces Landing | Datos anidados | Bytes | Batch SHA-256 |
|---|---|---:|---|---:|---|
| lote_01 | 2026-07 | 236279 | — | 19285088 | `070497de4791b4824ba5e6c122f6e1903811ec80ec5aed95c5baf9644a2e58fd` |
| lote_02 | 2026-08 | 42832 | 150755 detalles, 41725 pagos | 45069838 | `4cc98343b92e3f13dec597e37e94343aca6e1067bb841b6ac9150ee39a16b4fc` |

Ambos manifiestos se reportan `PUBLISHED`, intento 1. La segunda ejecución
secuencial se reportó `ALREADY_PUBLISHED`, con archivos, manifiesto y control
sin cambios. Esto es evidencia reportada de idempotencia secuencial, no una
garantía absoluta para ejecuciones concurrentes. La conciliación usó
manifiestos y checksums con resultados locales. Los objetos remotos no fueron
recontados físicamente.

## Argumentos de entrada del futuro Glue Job

Ejecutar por lote, usando las referencias confirmadas para ese lote:

| Argumento | Lote 01 | Lote 02 |
|---|---|---|
| `--bucket` | Bucket aprobado del proyecto | El mismo bucket aprobado |
| `--batch-id` | `lote_01` | `lote_02` |
| `--manifest-key` | `artifacts/manifests/incremental/lote=01/_published.json` | `artifacts/manifests/incremental/lote=02/_published.json` |
| `--manifest-version-id` | `URnU0ZUDQQeswB4afCR2eR8.y7CEK1R9` | `MVNqcTFq.Kl.zQfEdzRV5BNWPzD7uS75` |
| `--manifest-sha256` | `4795f260d0e82c1bfeaab1fe4c222760f7ba54befc258c3a211574a08c2ca737` | `d44f62ab8d04fe895ff3e1bab654599e0850bba3b90424a5dce2af63772b1eec` |
| `--control-table` | Tabla de control del entorno dev | Tabla de control del entorno dev |

Mediante una lectura consistente de DynamoDB (`ConsistentRead=True`), el job debe verificar que el ítem `(batch_id, stage=landing)` esté
`PUBLISHED`, y que `manifest_key`, `manifest_version_id` y
`manifest_sha256` coincidan con los argumentos. Debe obtener esa versión del
manifiesto, comprobar su SHA-256 y leer los objetos de datos usando cada
`s3_key` y `version_id` declarados. Validar el checksum de cada archivo antes
de transformarlo. La implementación del job corresponde a Juan.

## Interpretación de registros

- Lote 01 entrega CSV con 236279 registros de entrada en cuatro archivos.
- Lote 02 entrega JSONL con 42832 registros raíz, 2622 clientes y 40210 ventas.
  El archivo de ventas declara 150755 detalles y 41725 pagos como arreglos
  anidados.
- `totals.records` cuenta filas raíz de cada archivo. No cuenta detalles ni
  pagos anidados.
- 235312 es el conteo de registros esperado tras normalizar el lote 02 en
  Bronze.
- 471591 es el conteo esperado combinado de registros Bronze incrementales
  antes de deduplicación. Son referencias esperadas y no resultados ya
  producidos por el job.
- Expandir arreglos de detalles y pagos por separado para evitar un producto
  cartesiano. Preservar claves compuestas de factura, línea y pago y precisión
  decimal. La deduplicación y reconciliación con histórico pertenecen a Silver.

El lote 03 permanece reservado para la demostración final.

## Permisos para leer versiones exactas

La política Glue observada en el repositorio permite `s3:GetObject` para los
prefijos Landing y artefactos. No se encontró `s3:GetObjectVersion` en esa
política. Josue debe revisar y aprobar el permiso mínimo antes de ejecutar el
job:

- `s3:GetObjectVersion` sobre las claves del manifiesto y de los seis objetos
  incrementales, limitado al bucket y prefijos de esta entrega.
- `dynamodb:GetItem` sobre la tabla de control, limitado a las claves
  `lote_01` y `lote_02` mediante `dynamodb:LeadingKeys` cuando sea compatible.

No otorgar permisos de escritura Landing al consumidor Bronze. La concesión
efectiva y la prueba de acceso siguen pendientes.

## Secuencia de aceptación

1. Juan implementa el consumidor Glue según los seis argumentos y valida el
   manifiesto antes de leer cualquier archivo.
2. Josue verifica los permisos de lectura de versiones exactas y las referencias
   de cada lote, sin cambiar el manifiesto.
3. Ejecutar cada lote de forma controlada y registrar por separado estado Glue,
   conteos de salida y hashes de artefactos.
4. Reconciliar conteos Bronze con los valores de referencia y conservar los
   resultados como evidencia. Informar desviaciones para revisión de Juan.
5. No declarar Silver, Gold, DW ni serving completos por el solo hecho de
   completar este handoff. No procesar lote_03 antes de la demostración.

Las capturas locales de ambos lotes fueron verificadas posteriormente
desde WSL. La comparación antes/después confirmó que los archivos,
manifiestos y registros de control permanecieron sin cambios.
Esta verificación no realizó nuevas consultas a AWS.
