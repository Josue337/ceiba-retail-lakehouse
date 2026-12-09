# D23.5.3.C.4 — Validación oficial Monthly 017 en Neon

**Responsable técnico:** Juan David Guzmán Pérez

**Instalación y validación oficial:** Josué Bustamante

**Fecha de consolidación:** 2026-12-08T21:16:45-05:00

**Resultado:** PASS con observaciones HTTP.

## Alcance

Se instaló la migración 017 sobre la generación oficial Gold G1.
Se conservó el contrato de la función de reconstrucción mensual,
la separación de privilegios y la lógica de lectura de 016.

La validación sintética previa permanece documentada en
[d23-5-3-c3-monthly-017.md](d23-5-3-c3-monthly-017.md).
Sus resultados no deben confundirse con los del entorno oficial.

## Resultados oficiales

| Control | Resultado |
| --- | --- |
| Inicialización Monthly | PASS |
| Filas agregadas | 71.767 |
| Meses reconstruidos | 20 |
| Meses calendario conciliados | 24 |
| Diferencias | 0 |
| Tiempo de reconstrucción | 23,696 s |
| Almacenamiento auxiliar | 8.062 MiB |
| Idempotencia | 167 ms |
| Mediciones SQL | 36/36 PASS |
| Máximo SQL individual | 3646.406 ms |
| Máximo SQL concurrente | 5413.684 ms |
| Mediciones HTTP | 36/36 dentro del presupuesto |
| Máximo HTTP | 11356.052 ms |
| Auditoría local de evidencias | 54/54 PASS |

## Conciliación e idempotencia

Los cuatro granos fueron conciliados independientemente
contra los hechos y dimensiones oficiales, sin diferencias.

| Grano | Filas |
| --- | ---: |
| Producto (3) | 62.823 |
| Categoría (5) | 920 |
| Marca (6) | 8.004 |
| Total (7) | 20 |
| Total | 71.767 |

El reintento de G1 devolvió already_current, sin reconstruir
meses. Las instantáneas verificadas de filas, CURRENT, dirty
y metadatos MVCC coincidieron. La transacción de prueba
fue revertida.

## Rendimiento SQL

Se ejecutaron tres rondas individuales y concurrentes
para Productos y Pagos en tres escenarios temporales.

La autenticación utilizó directamente ceiba_api mediante
backend.database.connect_database. Se verificaron los
privilegios mediante OID, sin ampliar permisos.

| Escenario | Consulta | Mediana individual ms | Máximo individual ms |
| --- | --- | ---: | ---: |
| global | product | 81.252 | 98.834 |
| global | payment | 2927.358 | 3646.406 |
| months | product | 66.253 | 67.894 |
| months | payment | 2435.151 | 2511.349 |
| partial | product | 355.251 | 2842.322 |
| partial | payment | 91.874 | 97.374 |

Los 36 tiempos de ejecución SQL cumplieron los límites
estrictos de 5 segundos individuales y 8 segundos
concurrentes.

La elegibilidad Monthly fue verdadera para global y meses
completos, y falsa para enero parcial, que conserva la
ruta de respaldo.

## Rendimiento HTTP

Se ejecutaron 36 solicitudes GET firmadas mediante SigV4
contra API Gateway, con un máximo de dos consultas simultáneas.

Todas devolvieron HTTP 200, JSON válido y el contrato básico
esperado. Las respuestas fueron estables por escenario
y endpoint según los hashes registrados.

El máximo HTTP fue 11.356 segundos. Se cumplió el presupuesto de 15 segundos.

5 de las 36 solicitudes superaron los objetivos de referencia de 5/8 segundos.

No se considera demostrado el cumplimiento integral de
los objetivos HTTP de referencia.

El benchmark mide WSL a API Gateway y no acredita la
latencia extremo a extremo del navegador mediante Vercel.
La validación OIDC real de Vercel continúa pendiente.

## Recursos temporales

La validación local de Juan observó una reducción del pico
temporal de 628,17 MiB a 29,98 MiB (-95,23 %).

Ese resultado corresponde exclusivamente al laboratorio
PostgreSQL 17.12 con datos sintéticos.

En Neon se obtuvieron estadísticas acumuladas de archivos
y bytes temporales. No se midió el pico simultáneo real
ni se demostró una reducción equivalente en Neon.

La reconstrucción completa mantiene sus bloqueos hasta
terminar. La capacidad bajo una publicación incremental
oficial G2 todavía no ha sido comprobada.

## Seguridad y recuperación

Se conserva SECURITY DEFINER, propietario, ACL,
search_path y contrato de la función instalada.

El rol ceiba_api ejecuta las funciones analíticas,
pero no tiene acceso directo a los agregados auxiliares
ni autorización para ejecutar su reconstrucción.

El rollback 017 restaura la función de 016. Su aplicación
sobre Neon requiere una intervención independiente y
autorizada. No fue necesario ejecutarlo.

## Protección del lote 03

El lote 03 original permanece reservado para la presentación.

No se autoriza su carga a S3, procesamiento en ninguna
capa, ejecución del workflow incremental oficial ni
publicación Gold G2 antes de la sustentación.

La autorización de Fase B no elimina esta restricción.

Los benchmarks utilizaron Gold G1. Queda pendiente una
auditoría independiente en AWS para confirmar la ausencia
de carga y procesamiento del lote reservado.

## Limitaciones

- Tres muestras por combinación: no se estima un p95 poblacional.
- No se ejecutó la suite completa de pytest para esta intervención.
- Los resultados sintéticos y oficiales no son una comparación controlada.
- La validación SQL mide ejecución del servidor, no transferencia HTTP.
- La validación HTTP comprueba estructura básica y estabilidad,
  no una conciliación semántica completa de todos los campos.
- La capacidad temporal de una publicación futura no queda garantizada.
- La verificación de Vercel extremo a extremo continúa pendiente.

## Decisión

Aceptar 017 instalada sobre Gold G1 dentro del alcance
verificado, con observaciones HTTP registradas.

Esta decisión no autoriza cargar el lote 03 ni iniciar
la publicación oficial de Gold G2.

## Evidencia

[Evidencia consolidada](../evidence/d23-5-3-c4-monthly-017-neon.json).

Los cinco archivos originales se conservan en el directorio
privado de evidencias. El JSON consolidado registra sus
nombres, tamaños y SHA256 sin incluir planes completos,
credenciales o identificadores de solicitudes AWS.
