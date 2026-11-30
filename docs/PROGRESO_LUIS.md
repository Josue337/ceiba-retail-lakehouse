# Progreso de Luis, Data Engineering

Actualizado: 2026-11-29, hora de Colombia. Rama `feat/bronze-pipeline`.
Este registro distingue pruebas locales de integración completa en AWS.

| Etapa | Estado | Criterio pendiente para cerrarla |
|---|---|---|
| Entorno | Verificado localmente | Josue confirma el runtime Glue del equipo |
| Bronze histórico | 14 tablas y 3.872.362 filas conciliadas localmente | Integrar la extracción real de Landing, publicar en S3 y verificar con catálogo/Athena |
| Catálogos | Tres XLSX convertidos a CSV localmente | Josue confirma rutas de ingesta/crawler; conservar `BOG025` para la demostración |
| Bronze lote 01 | Cuatro tablas CSV procesadas localmente | Integrar Landing/S3 y conteos en Athena |
| Bronze lote 02 | Clientes y ventas JSONL procesados localmente; detalle y pagos expandidos por separado | Integrar Landing/S3 y conteos en Athena |
| Silver | Pendiente | Dedupe por claves compuestas, versionado, anulaciones, tardíos, DANE, cuarentena y reconciliación histórica + lotes 01/02 |
| Gold | Pendiente | Modelo estrella con grano y llaves, dimensión fecha, indicadores reconciliados y anonimización antes de Gold |
| Neon DW | Pendiente | Contrato con Josue y Juan David, carga idempotente de dimensiones/agregados y validación de API |
| Orquestación e integración | Pendiente con el equipo | Glue/Step Functions a demanda, control de lotes, seguridad y pruebas extremo a extremo |
| Lote 03 | Reservado | Preparar código con datos sintéticos; procesar el archivo entregado solo durante la demostración |

## Hallazgo inicial para Silver

Perfilado local de la clave completa `cod_tienda + prefijo + numero` en los
archivos originales: el lote 01 tiene 40.419 filas de factura y 40.258 claves
distintas; 161 filas repiten una clave dentro del lote. Frente al histórico,
419 filas tienen una clave ya vista, 100 tienen estado diferente y una fecha
`updated_at` posterior. El lote 02 tiene 40.210 filas y 40.050 claves
distintas; 160 filas repiten clave. Frente al conjunto histórico + lote 01,
418 filas tienen clave ya vista, 99 cambian de estado con actualización
posterior. Este perfil usa solo claves, estado y fecha; todavía no determina
cuántos registros son duplicados exactos ni resuelve empates de versiones.

Silver debe perfilar primero las versiones completas, los empates de
`updated_at` y la relación de detalles y pagos con cada versión. No se puede
sumar el volumen de Bronze como ventas nuevas netas.

Un segundo perfil detectó que las 161 repeticiones de clave dentro del lote
01 son filas de cabecera idénticas. En el lote 02, 156 de las 160 repeticiones
son filas JSON idénticas, pero cuatro claves tienen dos cabeceras con
`subtotal`, `descuento` y `total` distintos y el mismo `updatedAt`. Las
estructuras `detalle` y `pagos` no difieren en esas cuatro parejas. Hace
falta definir con el equipo si se retienen ambas en cuarentena, se aplica
una prioridad de fuente verificable o existe otra señal de orden. Elegir
por orden de archivo o importe sería arbitrario.

Las prioridades inmediatas son: (1) definir y probar Silver con datos reales de
histórico + lotes 01/02; (2) construir Gold con resultados conciliados; (3)
coordinar contratos de S3 y DW para llevar la implementación local a AWS.
Bronze no debe confundirse con ventas nuevas netas: conserva filas repetidas y
versiones que Silver todavía debe resolver.

Dependencias abiertas: Josue debe confirmar el contrato definitivo de Landing,
las rutas S3, el runtime y las bases/permisos del DW. Juan David debe confirmar
las consultas e indicadores que consumirá su API. Nadie debe publicar datos
personales en Git, Gold ni el tablero.
