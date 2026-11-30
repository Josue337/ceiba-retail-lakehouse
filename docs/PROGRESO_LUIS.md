# Progreso de Luis, Data Engineering

Actualizado: 2026-11-29, hora de Colombia. Rama `feat/bronze-pipeline`.
Este registro distingue pruebas locales de integración completa en AWS.

## Actualización del primer avance — 29 de noviembre

La rama incorpora `main` y el contrato oficial de Landing v1.0.0. El job
Bronze para las 17 fuentes (14 históricas y tres catálogos) está implementado,
empaquetado y probado localmente en Glue 5.0. El paquete y el procedimiento
de entrega a Josue están en `docs/BRONZE_GLUE_HANDOFF.md`.

Última validación: Ruff y formato correctos; Pytest Windows 4 aprobadas y dos
módulos Spark omitidos; contenedor Glue 5.0 sin red 23 aprobadas. El histórico
del dump local conserva la evidencia previa de 3.872.362 filas conciliadas.
El objetivo del Landing oficial es 17 fuentes y 3.872.647 filas, pero Bronze
todavía no se ha ejecutado sobre S3. Josue aún no ha autorizado la corrida ni
preparado el job; no se debe marcar la integración AWS como completada.

| Etapa | Estado | Criterio pendiente para cerrarla |
|---|---|---|
| Entorno | Verificado localmente; Glue 5.0 confirmado por el equipo | Ninguno para desarrollo local |
| Bronze histórico | 14 tablas y 3.872.362 filas conciliadas localmente; lector oficial S3 preparado | Ejecutar contra el Landing oficial y conciliar Parquet en S3 |
| Catálogos | Tres XLSX convertidos localmente y tres CSV oficiales incluidos en el contrato Bronze | Ejecutar los tres desde Landing; conservar `BOG025` para la demostración |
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

La prioridad inmediata del primer avance es coordinar con Josue el job Bronze,
ejecutar las 17 fuentes oficiales y conciliar sus salidas. Silver con lotes
01/02, Gold y el DW se retomarán después de cerrar esta entrega.
Bronze no debe confundirse con ventas nuevas netas: conserva filas repetidas y
versiones que Silver todavía debe resolver.

El contrato de Landing y Glue 5.0 ya están confirmados. Dependencias abiertas:
Josue debe revisar IAM, preparar el Glue Job y autorizar su ejecución; después
se validará la publicación real en S3. Para la siguiente entrega, coordinar
permisos del DW con Josue y consultas de API con Juan David. Nadie debe
publicar datos personales en Git, Gold ni el tablero.
