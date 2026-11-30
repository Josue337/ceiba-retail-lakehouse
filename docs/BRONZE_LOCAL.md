# Bronze histórico local

Este componente transforma una extracción CSV de las 14 tablas del histórico
en Parquet. No ejecuta deduplicación, ni carga S3, ni modifica Neon. Es una
implementación local de referencia. El flujo oficial desde Landing se documenta
en `docs/BRONZE_LANDING.md`.

## Entorno

Se usa la imagen oficial de Glue 5.0 fijada por digest en
`scripts/run_glue_local.ps1`. El runtime comprobado contiene Python 3.11.15,
Java Corretto 17.0.20 y Spark 3.5.4-amzn-0. No hace falta instalar otro Java
en Windows para este flujo. El contenedor usa dos CPU, límite de 6 GB de RAM
y no tiene red. Los originales y el repositorio se montan en solo lectura.

El entorno Windows `.venv` se reserva para Ruff, Pytest básico y herramientas
Python que no requieren Spark. Las pruebas Spark se ejecutan en Docker.
No se agregaron dependencias compartidas al proyecto.

## Contrato histórico provisional

- El esquema `pipelines/bronze/historical_schema.json` procede del DDL
  extraído del dump entregado, no de una inferencia sobre muestras.
- CSV con encabezado exacto en el orden del esquema, UTF-8, coma, comillas
  dobles y escape de comillas mediante duplicación. Nulo: `\N`.
- PostgreSQL se exporta con zona UTC. Bronze conserva instantes UTC;
  Silver y los indicadores deberán agrupar en `America/Bogota`.
- Los `numeric(p,s)` se conservan como `DecimalType(p,s)`, sin pasar por
  `float`. Se rechaza una fracción que requeriría redondeo, un desbordamiento,
  un tipo no convertible o un nulo en campo obligatorio del histórico.
- `TIME` se conserva como texto: Spark 3.5 no ofrece un tipo SQL TIME
  equivalente. No se interpreta como fecha ni se inventa zona horaria.
- `_origen=neon` identifica el origen lógico OLTP del histórico. En esta
  prueba se usa una restauración local del dump, no una extracción del Neon
  del equipo. Las evidencias deben indicar esa diferencia.
- `_fecha_ingesta` es un parámetro estable del lote. Usar la fecha real de
  preparación de la extracción, con offset; no renovarla en cada reintento.
- `_hash_registro` es SHA-256 del JSON de las columnas de negocio en orden
  de esquema, incluyendo nulos, decimales tipados e instantes UTC. No incluye
  metadatos de ejecución. El contrato de hash de los lotes debe normalizar
  a estos mismos tipos antes de comparar duplicados entre formatos.

## Preparar datos locales

La copia original permanece fuera del repositorio. Se restauró en el
contenedor `ceiba-luis-local-pg`, sin red ni puertos publicados, con la base
`ceiba_local`. El comando de restauración usa `--exit-on-error`,
`--no-owner` y `--no-privileges`. No se ejecutó SQL contra Neon.

Para exportar esa copia a una carpeta nueva:

```powershell
uv run python scripts/export_local_history.py --output ..\ceiba-data-local\historico
```

La carpeta de salida no debe existir. El script exporta solo las 14 tablas
registradas y produce `_source_counts.json` con los conteos SQL reales.
Esta utilidad es exclusiva de desarrollo local; no sustituye la ingesta de Josue.

## Ejecutar y comprobar

Desde la raíz del repositorio:

```powershell
uv run ruff check .
uv run ruff format --check .
uv run pytest
.\scripts\run_glue_local.ps1 -Mode test

$fechaLote = (Get-Item ..\ceiba-data-local\historico).CreationTimeUtc.ToString('o')
.\scripts\run_glue_local.ps1 -Mode historical `
  -InputDirectory ..\ceiba-data-local\historico `
  -OutputDirectory ..\ceiba-data-local\bronze-historico `
  -IngestedAt $fechaLote
```

`-Table canal_venta` permite procesar una sola tabla. Repetir exactamente el
comando comprueba hashes y devuelve `already_processed`, sin escribir otra
copia. Los tests del contenedor requieren `--with-integration` debido a un
plugin de la imagen; el script ya lo incluye. Los tests Spark aparecen
omitidos en Windows porque ese entorno no contiene PySpark.

## Salida y recuperación

Cada salida nueva vive en `fuente=<tabla>/lote=historical/`. Las salidas locales
previas con `lote=historico` son evidencia heredada y no se migran ni se
publican en S3. Incluye Parquet y un
archivo oculto para Spark, `_manifest.json`, con conteos y hashes de origen,
esquema, pipeline y archivos Parquet. Los errores de conversión muestran
columnas y cantidades, sin imprimir datos personales.

Se valida el CSV, se convierte con dos particiones de ejecución, se escribe
en un directorio temporal exclusivo, se relee el conteo y se verifica que
el origen no cambió antes de publicar por renombrado local. Un bloqueo por
tabla impide ejecuciones concurrentes. La idempotencia se aplica por tabla,
no como transacción conjunta de las 14 tablas: un reintento puede continuar
las pendientes y verificar las ya publicadas.

Un origen, esquema o código diferente para el mismo lote provoca un error,
sin sobrescribir el resultado anterior. Una interrupción abrupta podría
dejar un bloqueo: comprobar que no quede un proceso activo antes de retirarlo
manualmente. No se eliminan automáticamente bloqueos de otras ejecuciones.

Este protocolo no es una transacción S3. Antes de ejecutar en AWS se debe
acordar el contrato de entrada, publicación, control de lotes y reintentos.

## Evidencia local del 29 de noviembre de 2026

Se restauró el dump entregado en PostgreSQL 16 aislado. Las 14 tablas sumaron
3.872.362 registros. Se exportaron las 14 tablas a CSV y se procesaron con
la imagen Glue 5.0. La conciliación independiente entre PostgreSQL y Parquet
terminó con `status=passed`: 3.872.362 filas en ambos lados, 0 errores de
conversión, claves de negocio únicas en el histórico y cinco columnas de
control presentes. El segundo procesamiento devolvió `already_processed`
en las 14 tablas.

Las consultas independientes a PostgreSQL y la lectura Parquet dieron los
mismos importes en pesos: `factura.total`, `detalle_factura.total_linea` y
`pago_factura.valor` = 98.990.739.375,63 cada uno. La suma de cantidades de
detalle fue 3.172.010,117. Estas igualdades describen el histórico del dump;
no son un resultado de Silver, Gold o lotes incrementales.

Puertas de calidad ejecutadas: `uv run ruff check .` pasó;
`uv run ruff format --check .` pasó; `uv run pytest` obtuvo 2 aprobadas y
1 módulo Spark omitido por ausencia de PySpark en Windows; la ejecución del
contenedor Glue con `--with-integration` obtuvo 10 aprobadas. El reporte
completo y los Parquet están fuera del repositorio en
`../ceiba-data-local/bronze_validation.json` y `../ceiba-data-local/bronze-historico`.

## Alcance pendiente

La limpieza Silver, lotes 01/02, Gold, carga DW e integración AWS se completan
en etapas posteriores. El lote 03 está reservado para la demostración y no se
monta en el contenedor de procesamiento histórico.

## Catálogos externos

`scripts/convert_catalogs.py` convierte los tres XLSX originales a CSV UTF-8
fuera del repositorio, tal como pide la presentación antes del crawler. Es una
conversión de formato: mantiene el ancho original de metas y las filas con
valores ausentes. Rellena con ceros a la izquierda los códigos DANE de
departamento (2 caracteres) y municipio (5 caracteres), y rechaza códigos o
importes de metas con formato inesperado. No edita las hojas de origen.

```powershell
uv run --with openpyxl==3.1.5 python scripts/convert_catalogs.py `
  --input "C:\Users\Luis Vanegas\Downloads\paraq\drive_proyecto_retail\drive\catalogos" `
  --output "C:\Users\Luis Vanegas\Documents\parajosue\ceiba-data-local\catalogos_csv"
```

Resultado observado: 62 municipios, 72 festivos y 151 filas de tienda con
3.509 metas no vacías. Hay 150 tiendas en el dump histórico. La fila adicional
`BOG025` tiene una meta para septiembre de 2026 y no está en la tabla
histórica `retail.tienda`; no se carga a Gold antes de verificar las novedades
de septiembre durante la demostración. Estas filas siguen presentes en el CSV
de salida, preservando el original para su uso posterior.
