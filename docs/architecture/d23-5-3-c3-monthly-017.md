# D23.5.3.C.3 — Reconstrucción mensual secuencial

**Responsable técnico** Juan David Guzmán Pérez · **Revisión** Josué Bustamante

## Objetivo y solución

016 reconstruye los agregados con una agrupación global. Durante esa operación
coexisten archivos temporales de ordenamiento de distintos granos. 017 acota
cada agrupación a un mes mediante un rango semiabierto en `dim_fecha.fecha`.
En reconstrucción completa, obtiene los meses de la dimensión de fechas.
En incremental, usa los meses de `dirty`. Para cada mes conserva los cuatro
granos y `COUNT(DISTINCT factura_id)`. Las sumas de cantidad y venta del grano
producto conservan el tipo numérico exacto.

El primer plan mensual recorría las 730.000 facturas por mes. Se conservó la
búsqueda parametrizada por `fecha_id` con un `JOIN LATERAL` y `OFFSET 0`,
lo que evita que el optimizador aplane esa unión. El plan genérico ejecutado
para enero de 2025 usó `dim_fecha_fecha_key`, `idx_factura_fecha` y
`fact_ventas_factura_id_linea_key`. La búsqueda de facturas tuvo 31
iteraciones, una por día, con 1.201 filas por iteración en promedio.
Para diciembre de 2026 el mismo plan no encontró facturas ni ejecutó la
búsqueda de detalles. Se descartó otra variante con un arreglo de fechas
porque el plan de enero consumió más buffers y tardó más.

La función conserva el bloqueo asesor, los bloqueos SHARE, las validaciones de
identidad y recibo, la verificación de almacenamiento y el contrato JSONB.
El borrado y las inserciones de cada mes quedan dentro de la transacción del
llamador. La función actualiza el CURRENT auxiliar al terminar los meses
y luego limpia `dirty`. En una reconstrucción completa, `months_rebuilt`
cuenta los meses con grano 7. En incremental, cuenta los meses registrados
como afectados, incluso cuando un mes queda vacío.

## Validaciones dirigidas

| Validación | Resultado observado |
| --- | --- |
| 1. Equivalencia 016 ↔ 017 | 79.660 filas en cada versión. `EXCEPT ALL` en ambos sentidos devolvió cero diferencias. |
| 2. Inicialización G1 | Ambas devolvieron `rebuilt`, generación 1, 79.660 filas y 20 meses con ventas aprobadas dentro de 24 meses de calendario. La lectura mensual quedó habilitada. |
| 3. Incremental G2 | La transacción sintética publicable devolvió `incremental`, generación 2, 79.671 filas y 3 meses. Conservó las versiones MVCC de las filas no afectadas y limpió `dirty`. |
| 4. Cambio de dimensión | Editar una categoría activó `full_rebuild`. G2 devolvió `rebuilt` con 79.691 filas, 22 meses y la categoría corregida. |
| 5. Correcciones y anulaciones | El fixture sumó 0,01 a una línea histórica, corrigió otra a 4,99 y anuló una factura. La política excluyó el estado `A` y el resultado G2 reconcilió exactamente. |
| 6. Idempotencia y rechazos | Reintentar G1 devolvió `already_current` y cero meses. La función rechazó fingerprint incorrecto, recibo faltante, número de filas inconsistente y cambios pendientes en la misma generación. |
| 7. Atomicidad | El trigger de prueba lanzó `P0170` al comenzar abril de 2025, tras comprobar tres meses insertados y el CURRENT auxiliar aún en G1. El rollback del refresco restauró valores y versiones MVCC de los agregados. El rollback de la publicación restauró hechos, recibos, ambos CURRENT y `dirty`. |
| 8. Permisos y Gold | Se comprobaron OID, propietario, ACL, `SECURITY DEFINER`, `search_path`, los 24 triggers, los permisos ETL/API y los bloqueos. Las transacciones se ensayaron por SQL como `ceiba_etl` y se contrastó el resultado con las validaciones del loader, cuya versión contractual es `016`. |
| 9. Rendimiento y temporales | La pareja controlada midió un pico temporal sensiblemente inferior y un tiempo de reconstrucción mayor. Las cifras figuran abajo. |
| 10. Conciliación independiente | 24 meses por generación, cuatro agrupaciones separadas por mes, cero diferencias en G1 y G2. Se cotejaron facturas distintas, cantidades y ventas contra hechos y dimensiones comerciales. |

G2 se ensayó en transacciones de prueba revertidas. El rollback SQL de 017
restauró el MD5 `3b5a5dd5fddaae991f9fe2c4ab4f2f38`. Los hashes de las
filas agregadas, CURRENT auxiliar y `dirty` coincidieron antes y después.
Se mantuvieron el OID `17609`, el propietario `ceiba_admin`, el permiso de
ejecución para `ceiba_admin` y `ceiba_etl`, y los 24 triggers habilitados.
La copia local quedó en G1 con 017 instalada.

## Medición controlada

| Métrica de reconstrucción G1 | 016 global | 017 secuencial | Cambio |
| --- | ---: | ---: | ---: |
| Tiempo de llamada | 13,390 s | 17,541 s | +31,00 % |
| Temporales acumulados | 781.698.032 B | 665.010.176 B | −14,93 % |
| Archivos temporales creados | 17 | 60 | +252,94 % |
| Pico simultáneo observado | 658.685.952 B (628,17 MiB) | 31.440.896 B (29,98 MiB) | −95,23 % |
| Archivos simultáneos observados, máximo | 15 | 3 | −80,00 % |
| Tamaño auxiliar total, incluidos índices | 9.494.528 B | 9.175.040 B | −3,37 % |
| Muestras | 247 | 320 | |
| Intervalo efectivo, mediana | 56,146 ms | 56,086 ms | |
| Intervalo efectivo, mínimo a máximo | 55,272–59,567 ms | 55,054–58,085 ms | |

Ambas versiones quedaron por debajo del límite auxiliar de 100 MiB.
Las dos ventanas comenzaron y terminaron con cero archivos visibles.
El intervalo nominal fue de 50 ms y el efectivo incluye el costo de
enumerar archivos, tomar el timestamp y escribir la muestra.

La ejecución fue local por socket Unix en PostgreSQL 17.12 con 2 CPU, 2 GiB,
red deshabilitada, `work_mem=4MB` y el mismo fixture G1. Se midió primero
016 y luego 017, con las tablas de agregados y CURRENT auxiliar truncadas
antes de cada corrida. Se verificó la ausencia de otros clientes al inicio.
Se midió el tiempo de la llamada SQL con `psql`; la comprobación de
equivalencia, los planes y la conciliación quedaron fuera de esa ventana.
Las cachés del SO y PostgreSQL conservaron el efecto de las corridas
anteriores. Una pareja controlada permite comparar esta ejecución y tiene
alcance limitado para estimar la variabilidad.

`pg_stat_database` registra bytes acumulados escritos y archivos generados
durante la ventana. El pico simultáneo es el mayor total de tamaños de archivos
observado en `PGDATA/base/pgsql_tmp`, sin tablespaces personalizados. El
muestreo puede perder picos entre observaciones y archivos que desaparecen
mientras se recorre el directorio. Por tanto, el pico observado es una cota
inferior del pico real. El monitor corre como `postgres`, termina al cerrar su
entrada en el modo del runner y tiene un límite de duración dentro del
contenedor. Se detuvo el monitor residual PID 199 tras validar su comando y se
comprobó la limpieza al finalizar.

## Decisión para revisión

**Aprobar 017 como candidata local y aplazar su instalación en Neon.** La
reducción del pico ataca el problema de espacio temporal y la conciliación
respalda la corrección. La reconstrucción completa tarda más, genera más
archivos y mantiene los bloqueos hasta terminar el último mes. Para autorizar
la instalación oficial, Josué debe revisar la tolerancia a esa ventana y la
capacidad temporal, los límites de ejecución y el comportamiento concurrente
en el entorno de Neon. La medición local aporta evidencia sobre esta copia
sintética y esta configuración.

## Archivos y reproducción

- `sql/migrations/017_monthly_sequential_refresh.sql` y
  `sql/rollback/017_monthly_sequential_refresh.sql` contienen el cambio y
  la restauración exacta de la función.
- `scripts/benchmarks/query_optimization/monitor_monthly_temp.sh` implementa el
  muestreo acotado. `monthly_017_reconciliation.sql` verifica los cuatro granos.
- `run_monthly_017_validation.sh`, `monthly_017_cases.sql` y
  `monthly_017_after_fixture.sql` reproducen las mediciones y las pruebas.
- `PROJECT_STATUS.md` registra el cierre de la validación local.
- [Evidencia estructurada](../evidence/d23-5-3-c3-monthly-017.json)

Con la copia original de trabajo en el estado vacío bajo 016, ejecutar
`baseline` y luego `candidate` mediante el runner con el mismo directorio de
salida. Desde la copia ya inicializada en G1 con 017, `repeat` reinicia
las dos tablas auxiliares requeridas y ejecuta la pareja controlada. Los modos
`plans` y `verify` ejecutan los planes y las pruebas dirigidas. El runner fija el
contenedor, la base y el socket local y valida la configuración antes de operar.

`git diff --check` y la verificación de hashes de 015, 016 y la prueba
protegida de septiembre pasaron. Ruff detectó seis hallazgos de lint y un
archivo por reformatear, todos en esa prueba protegida y ya presente al
comenzar. La suite completa de pytest quedó fuera de la intervención. Las
pruebas dirigidas se ejecutaron en PostgreSQL.
