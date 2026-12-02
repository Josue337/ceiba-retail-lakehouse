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

## Siete argumentos del job Bronze incremental

Cada futura ejecución autorizada usa las referencias confirmadas de un lote.

| Argumento | Procedencia | Lote 01 | Lote 02 |
|---|---|---|---|
| `--bucket` | Fijo por Terraform | Bucket aprobado del proyecto | Mismo bucket |
| `--control-table` | Fijo por Terraform | Nombre simple de la tabla Landing (`${local.name_prefix}-batches`) | Misma tabla Landing |
| `--etl-control-table` | Fijo por Terraform | Nombre simple de la tabla ETL (`${local.name_prefix}-etl-batches`) | Misma tabla ETL |
| `--batch-id` | Por ejecución | `lote_01` | `lote_02` |
| `--manifest-key` | Por ejecución | `artifacts/manifests/incremental/lote=01/_published.json` | `artifacts/manifests/incremental/lote=02/_published.json` |
| `--manifest-version-id` | Por ejecución | `URnU0ZUDQQeswB4afCR2eR8.y7CEK1R9` | `MVNqcTFq.Kl.zQfEdzRV5BNWPzD7uS75` |
| `--manifest-sha256` | Por ejecución | `4795f260d0e82c1bfeaab1fe4c222760f7ba54befc258c3a211574a08c2ca737` | `d44f62ab8d04fe895ff3e1bab654599e0850bba3b90424a5dce2af63772b1eec` |

Terraform usa `non_overridable_arguments` para el bucket y los dos nombres de
tabla distintos. El invocador autorizado debe validar los cuatro nombres
exactos de las opciones por ejecución y sus valores como una sola referencia
de lote. Debe rechazar argumentos extra y ajustes del runtime sin aprobación.

El job lee con `ConsistentRead=True` el ítem `(batch_id, stage=landing)` de
la tabla Landing y valida `PUBLISHED`, clave, versión y hash del manifiesto.
Lee esa versión del manifiesto y cada `s3_key` con el `version_id` declarado.
Verifica los checksums antes de transformar. El código Bronze integrado en
PR #13 usa la tabla ETL para el ítem `(batch_id, stage=bronze)`.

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

## Permisos y publicación de Bronze

El rol dedicado definido en Terraform limita `s3:GetObjectVersion` de Landing
a estas seis claves de datos y a los dos manifiestos de la tabla anterior.

| Lote | Claves exactas de datos |
|---|---|
| 01 | `landing/incremental/lote=01/clientes.csv`, `landing/incremental/lote=01/detalle_factura.csv`, `landing/incremental/lote=01/facturas.csv`, `landing/incremental/lote=01/pagos_factura.csv` |
| 02 | `landing/incremental/lote=02/clientes.jsonl`, `landing/incremental/lote=02/ventas.jsonl` |

El rol limita `GetItem` a la tabla Landing y `GetItem` y `PutItem` a la
tabla ETL, con `LeadingKeys` para `lote_01` y `lote_02` y `Null=false` en
ambas. `LeadingKeys` aplica a `batch_id`. El código selecciona `stage`, la
sort key. Las salidas se limitan a las cuatro tablas de cada corrida y a su
manifiesto Bronze en `bronze/incremental/lote=<01|02>/runs/<id>/`.

La publicación queda confirmada con `PUBLISHED` en la tabla ETL. Este ítem
es la referencia a la clave, versión y SHA-256 del manifiesto Bronze que deben
usar futuros consumidores. Si el manifiesto existe y falta la confirmación,
tratar esa corrida como incompleta. La matriz IAM, el procedimiento de
recuperación y los riesgos de concurrencia y retención están en la
[arquitectura de Glue](../architecture/phase2-glue-infrastructure.md).

## Secuencia de aceptación

1. Juan entrega el script y ZIP del contrato de siete argumentos. Josue
   verifica su existencia, registra el `VersionId` y SHA-256 de ambos contra
   la revisión aprobada y confirma las referencias Landing de cada lote.
2. Mantener los jobs deshabilitados hasta aprobar el invocador, los permisos
   efectivos, la retención y la compatibilidad del committer en Glue 5.0, con
   pruebas de concurrencia y recuperación. La creación de la tabla ETL y la
   activación de Glue tienen aprobaciones separadas.
3. Tras autorización de ejecución, procesar los lotes en secuencia y registrar
   estado Glue, ítem de control ETL, inventario, conteos y hashes por separado.
4. Reconciliar los conteos con los valores de referencia y conservar los
   resultados como evidencia. Informar desviaciones para revisión de Juan.
5. No declarar Silver, Gold, DW ni serving completos por el solo hecho de
   completar este handoff. No procesar lote_03 antes de la demostración.

Las capturas locales de ambos lotes fueron verificadas posteriormente
desde WSL. La comparación antes/después confirmó que los archivos,
manifiestos y registros de control permanecieron sin cambios.
Esta verificación no realizó nuevas consultas a AWS.

## Estado de infraestructura ETL — checkpoint 168-B.8.1

El operador reportó que la tabla de control ETL fue desplegada de forma
independiente, con `phase2_glue_jobs = {}`. Las lecturas consistentes
reportadas confirmaron los dos controles Landing como `PUBLISHED` y ausencia
de ítems `(lote_01, bronze)` y `(lote_02, bronze)` en ETL. Glue reportó solo
el job histórico; Bronze incremental, Silver y Gold siguen desactivados.
Esto valida la preparación del control ETL, no la ejecución del procesamiento.
Los resultados son `operator_reported` y están en
[la evidencia del despliegue](../evidence/bronze-etl-infrastructure-validation.json).

Antes del piloto de Bronze siguen pendientes la validación del invocador,
los artefactos aprobados, el committer Glue 5.0, el aislamiento IAM entre
stages, las pruebas de concurrencia y recuperación, y la política de
retención/limpieza. Las 56 pruebas IAM son estáticas y no evalúan autorización
efectiva AWS. Mantener lote 03 reservado.
