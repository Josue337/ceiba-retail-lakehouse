# Evidencia AWS de Bronze — avance 1

Fecha: 30 de noviembre de 2026, hora de Colombia. Región: `us-east-2`.
Job: `ceiba-retail-lakehouse-dev-bronze`, Glue 5.0, 2 trabajadores G.1X,
15 minutos de tiempo máximo y cero reintentos automáticos.

## Piloto `canal_venta`

| Run | Estado | Hallazgo |
|---|---|---|
| `jr_ad312126bb3bb0e05f12138b4959baec13f042f8197c7f7ce32c510a554e5b41` | Failed | El `botocore` de Glue rechazó `IfNoneMatch` en `put_object`. Dejó un Parquet sin manifiesto. |
| `jr_337a558441c70963eb6c995520e5c28e5d9e575bc6f7ccfee9303c82fde5921b` | Failed | La primera recuperación trató una diferencia de `nullable` tras leer Parquet como discrepancia de datos. |
| `jr_8db0eabedda641a6d5060e7493305276672898ee1001d6e730e4921fceb2af4c` | Succeeded | Comparó los datos sin reescribir el Parquet y publicó `_published.json` con 4 filas. |

Se descargaron el CSV oficial y el Parquet del piloto fuera del repositorio.
La imagen local de Glue 5.0 confirmó cuatro filas por lado y cero diferencias
con `exceptAll` en ambas direcciones. Athena registró la tabla
`ceiba_retail_lakehouse_dev_bronze.canal_venta` y `SELECT count(*)` devolvió 4
(consulta `6586b830-0618-41da-85b0-21b06549293a`). El manifiesto indica
`source=canal_venta`, `batch_id=historical`, `rows=4` y la ruta Parquet esperada.

## Histórico completo y catálogos

Run `jr_6eca3d012fac4c71ac1bb78bfa99c5d395e692eaf030f601e7941cf6be083f37`:
`Succeeded` en 3 min 11 s. Usó el ZIP de Bronze bajo
`artifacts/bronze/aa43a0f/ceiba_bronze_lib.zip`, SHA-256 local
`d37c04779cf0c4556c5b85e7936f3ffccad5712b67970352149d043b72298dab`.
La ejecución incluyó las 17 fuentes del contrato y releyó cada Parquet para
validar el conteo antes de publicar su manifiesto.

La lectura independiente de los manifiestos en S3 encontró 17 marcadores y
sumó 3.872.647 filas declaradas:

Después se ejecutó `scripts/reconcile_bronze_publication.py` desde CloudShell.
Contrastó cada identidad con el contrato y el checksum actual de Landing,
además de comprobar que existe Parquet en cada prefijo. Devolvió
`manifest_reconciled`, 17 fuentes y 3.872.647 filas. El reporte está en
`docs/evidence/bronze_publication_20261130.json` y en
`artifacts/bronze/aa43a0f/bronze_publication_report.json` de S3.

| Fuente | Filas declaradas |
|---|---:|
| caja | 1.309 |
| canal_venta | 4 |
| categoria | 58 |
| cliente | 120.011 |
| detalle_factura | 2.360.406 |
| divipola_geografia | 62 |
| factura | 648.246 |
| festivos_colombia | 72 |
| horario_tienda | 1.246 |
| marca | 400 |
| medio_pago | 7 |
| metas_venta | 151 |
| pago_factura | 673.044 |
| precio_producto | 64.008 |
| producto | 3.465 |
| tienda | 150 |
| zona_comercial | 8 |
| **Total** | **3.872.647** |

El conteo físico independiente en Athena coincidió en las 17 tablas y sumó
3.872.647 filas. El script `scripts/catalog_bronze_athena.py` creó o verificó
las tablas externas en `ceiba_retail_lakehouse_dev_bronze` y comparó cada
`SELECT count(*)` con el contrato. Los 34 ID de consulta, conteos y estado
`reconciled` están en `docs/evidence/bronze_athena_20261130.json`; una copia
quedó en `artifacts/bronze/aa43a0f/bronze_athena_report.json` de S3. No se ha
modificado Terraform ni IAM, ni se ha procesado el lote 03.

## Calidad local

`uv run ruff check .` y `uv run ruff format --check .` pasaron. `uv run pytest`
obtuvo 8 aprobadas y 2 módulos Spark omitidos en Windows. La imagen local de
Glue 5.0 obtuvo 31 aprobadas después de agregar la catalogación. Las pruebas con
datos sintéticos no sustituyen las comprobaciones reales anteriores.

Durante las ejecuciones Glue registró avisos `cloudwatch:PutMetricData`
denegado para el rol del job. No causaron los fallos del piloto ni impidieron
el run completo; corresponde informar a Josue para que evalúe IAM de métricas.
