# Bronze incremental local

## Lote 01, julio de 2026

Los cuatro CSV entregados se leen con encabezados y orden exactos verificados
contra el esquema de las tablas OLTP. Los campos vacíos se conservan como
nulos; los `numeric(p,s)` se convierten a decimales con validación contra
pérdida de precisión. Se preservan las claves compuestas y todas las filas,
incluidas las que Silver tendrá que comparar con el histórico. Landing y los
archivos originales permanecen inmutables.

Para ejecutar con la imagen local de Glue 5.0:

```powershell
$entrada = '<carpeta local>/lote_01'
$salida = '<carpeta local>/bronze-lote-01'
$fecha = (Get-Item $entrada).CreationTimeUtc.ToString('o')
.\scripts\run_glue_local.ps1 -Mode lote01 `
  -InputDirectory $entrada -OutputDirectory $salida -IngestedAt $fecha
```

La carpeta de salida debe estar separada del repositorio y los originales.
La marca temporal debe mantenerse estable para repetir el lote. Las salidas
quedan en `fuente=<tabla>/lote=01/`, con Parquet y manifiesto de conteos y
hashes. Si el origen cambia, no se sobrescribe un lote ya publicado.

| Tabla | Filas CSV | Filas Parquet |
|---|---:|---:|
| cliente | 2.628 | 2.628 |
| factura | 40.419 | 40.419 |
| detalle_factura | 151.280 | 151.280 |
| pago_factura | 41.952 | 41.952 |

La corrida local finalizó sin errores de conversión. Una segunda ejecución
devolvió `already_processed` para las cuatro tablas. En el contenedor Glue,
11 pruebas pasaron, incluida una prueba sintética de nulos, decimales,
conservación de duplicados e idempotencia del lote 01.

Bronze aún no decide qué facturas repetidas o anuladas deben aparecer en
los KPIs. Esa resolución pertenece a Silver. El lote 02 JSONL, la limpieza
Silver y la integración AWS siguen pendientes. El lote 03 no se procesa
antes de la demostración.
