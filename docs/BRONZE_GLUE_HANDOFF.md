# Entrega a Josue: job Bronze de Glue 5.0

## Estado

El job AWS está desplegado. El piloto `canal_venta`, la corrida `all` y la
conciliación física de 17 tablas en Athena terminaron correctamente el 30 de
noviembre de 2026. Los fallos iniciales, sus correcciones y los ID de consulta
están en `docs/BRONZE_AWS_EVIDENCE.md`. El prefijo `ee8e8c4` es el artefacto
anterior y no debe reutilizarse; el ZIP vigente está bajo
`artifacts/bronze/aa43a0f/`.

## Archivos para el job

Desde esta rama, construir fuera del repositorio:

```powershell
uv run python scripts/build_bronze_glue_bundle.py --output <directorio-nuevo>
```

El resultado contiene `ceiba_bronze_job.py` y `ceiba_bronze_lib.zip`, con
hashes SHA-256 informados por el script. El ZIP corregido vigente está en
`../ceiba-data-local/bronze-glue-bundle-20261130-pilot-recovery-v2/`;
su SHA-256 es
`d37c04779cf0c4556c5b85e7936f3ffccad5712b67970352149d043b72298dab`.
El ZIP incluye el contrato oficial de
Landing, el esquema tipado histórico y el código Bronze. No contiene datos,
credenciales ni un dump PostgreSQL. La generación falla si el directorio ya
existe para evitar reemplazos accidentales.

Artefacto local anterior de Luis (no usar para reintento):
`../ceiba-data-local/bronze-glue-bundle-20261129-v4/`. Se construyó después
de los últimos ajustes del job. SHA-256 de `ceiba_bronze_job.py`:
`bb9f664056f05597f903728d99be5b258f1fb53edfdda5da22445a1731046fdd`.
SHA-256 de `ceiba_bronze_lib.zip`:
`4cf53ecc295d0b4ebafccd1865810ba583a508152a58da86e74eae9bb037e8a7`.
Josue puede generar los mismos archivos desde esta rama y comparar sus hashes.

El ZIP intermedio del 29 de noviembre (`ef6c8f2e...e22c31043`) no sirve para
recuperar el piloto: confundía el cambio de `nullable` al releer Parquet con
una diferencia de contenido. El diagnóstico local verificó las cuatro filas
con `exceptAll` en ambos sentidos y 0 diferencias.

El job existente usa estos parámetros; al repetir pruebas se debe seleccionar
el ZIP vigente y la fuente requerida:

| Parámetro | Valor |
|---|---|
| ScriptLocation | URI S3 de `ceiba_bronze_job.py` |
| `--extra-py-files` | URI S3 de `ceiba_bronze_lib.zip` |
| `--bucket` | Nombre del bucket del Lakehouse, sin `s3://` |
| `--source` | `canal_venta` para la prueba pequeña; luego `all` |

El código usa `boto3` y Spark del runtime. El rol necesita `s3:GetObject` y
`s3:ListBucket` para Landing/Bronze, y `s3:PutObject` para Bronze. Las políticas
actuales de `infrastructure/modules/security/iam.tf` incluyen estas acciones;
Josue debe comprobar la configuración efectiva antes de ejecutar. No se
requieren permisos de escritura en Landing ni acceso a Neon.

## Secuencia coordinada de aceptación

1. Josue revisa IAM, destino de artefactos, configuración Glue, presupuesto y
   política de lectura de particiones que exija `_published.json`.
2. Subir el ZIP corregido bajo un prefijo nuevo. Para recuperar exclusivamente
   `canal_venta`, iniciar el job con `--source canal_venta`,
   `--resume-existing` y `--extra-py-files` apuntando al ZIP nuevo. El código
   compara las filas existentes con la transformación actual antes de publicar
   el manifiesto. Comprobar los 4 registros en Parquet y el manifiesto.
3. Ejecutar `all` con el ZIP nuevo y sin `--resume-existing`. Las fuentes ya
   publicadas se verifican y devuelven
   `already_processed`; el resto debe completar 14 tablas y tres catálogos.
4. Guardar el ID de ejecución, estado del job y las líneas JSON por fuente de
   CloudWatch. No incluir registros de clientes en la evidencia.
5. Con acceso de solo lectura al bucket, verificar los 17 manifiestos y objetos
   Parquet:

```powershell
uv run python scripts/reconcile_bronze_publication.py `
  --bucket <nombre-del-bucket> `
  --source canal_venta `
  --profile <perfil-autorizado> `
  --report <ruta-fuera-del-repositorio>/bronze-pilot.json

uv run python scripts/reconcile_bronze_publication.py `
  --bucket <nombre-del-bucket> `
  --source all `
  --profile <perfil-autorizado> `
  --report <ruta-fuera-del-repositorio>/bronze-publication.json
```

El reporte comprueba el contrato, checksum actual de Landing, lote, URI, filas
declaradas en cada manifiesto y existencia de Parquet. Es una comprobación de
publicación; los conteos físicos se obtienen del job al releer el Parquet y,
si el equipo lo requiere, se confirman con Athena después de catalogar Bronze.
El objetivo es 17 fuentes y 3.872.647 filas. No informar ese resultado como
alcanzado hasta disponer de la corrida real y su reporte.

## Fallos y reintentos

El manifiesto `_published.json` es el punto de confirmación. Si un job se
interrumpe antes de escribirlo, los archivos de esa partición no son válidos
para consumidores ni para el crawler. No se borran ni sobrescriben
automáticamente. Un prefijo sin manifiesto exige inspección y recuperación
explícita de una sola fuente con `--resume-existing`; el proceso compara
contenido completo antes de publicar. `all` se detiene ante ese prefijo, para
que la falla no quede oculta.
