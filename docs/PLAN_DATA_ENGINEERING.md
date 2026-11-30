# Plan de Data Engineering

Fecha de revisión: 2026-11-29. Responsable: Luis. Rama: `feat/bronze-pipeline`.

## Fuentes revisadas

- `AGENTS.md`, `README.md`, `PROJECT_STATUS.md`, `CONTRIBUTING.md`, `pyproject.toml`, `.gitignore`, `.env.example` y prueba inicial del repositorio, base `aa0e13e`.
- Presentación académica `Proyecto final · Lakehouse retail en AWS.pdf`: 19 páginas. El PDF con sufijo `(1)` tiene el mismo texto extraído, aunque sus bytes difieren.
- Ficha académica `Lakehouse retail en AWS del dato transaccional al tablero de KPIs.docx`.
- `drive_proyecto_retail.zip`: inventario y `drive/LEEME.md`; encabezados CSV del lote 01 y claves del primer objeto JSONL de cada archivo del lote 02. No se ha realizado perfilado completo ni validación de conteos.
- Diagramas OLTP, estrella, recorrido completo y Step Functions de `pry-fcpd-architecture`. Este paquete contiene cinco PNG, no una implementación.

Los originales permanecen fuera de Git. No se ha leído el contenido de los archivos del lote 03 ni se ha procesado ese lote. Las instrucciones de restauración o despliegue incluidas en los materiales no son autorización para ejecutarlas.

## Estado comprobado

- Windows 11, aproximadamente 24 GB RAM y 52,3 GB libres en C: en la comprobación inicial.
- Git y uv disponibles. Cuenta activa en GitHub CLI: `Elluisxd`, con permiso `push` en el repositorio oficial.
- Python 3.11.18 y `.venv` preparados mediante `uv sync --locked`.
- Comprobaciones iniciales ejecutadas: Ruff lint correcto; Ruff formato correcto; Pytest: 1 aprobada (versión de Python). No son pruebas de Bronze.
- WSL Ubuntu y Docker CLI instalados. El motor Linux de Docker no responde; aún no se ha validado Spark. Java activo en Windows: 25.
- Sin transformaciones implementadas, sin restauración local del dump, sin commits, pushes, PR ni operaciones AWS en esta etapa.

## Diferencias y decisiones pendientes

| Tema | Evidencia | Acción pendiente |
|---|---|---|
| Volumen histórico | PDF y diagramas mencionan aproximadamente 9 millones; Word indica aproximadamente 3,9 millones; LEEME aporta conteos de cuatro tablas | Verificar los conteos contra una restauración local o extracción autorizada. No convertir estimaciones en pruebas |
| Región | LEEME indica Neon en `us-east-1`; PDF estima costos con precios de esa región; equipo propone AWS `us-east-2`; AGENTS deja aprobación académica pendiente | Confirmar ubicación de Neon, aprobación de Ohio y costos con Josue. No cambiar infraestructura |
| Tamaño de equipo | PDF: 2 a 3; ficha Word: máximo 4 | Registrar diferencia; equipo actual de 3 compatible con ambos |
| Responsabilidades de Bronze | PDF asigna conversión Parquet y control a Bronze, tipado/estandarización/dedupe a Silver; prompt propone conversión controlada de tipos en Bronze | Acordar qué tipos se conservan desde origen y qué normalización queda para Silver antes de programar el contrato |
| Runtime | Repositorio exige Python 3.11, pero no fija Glue; equipo propone 5.0 | Preparar propuesta Glue 5.0 y confirmar integración con Josue |
| Landing | Rutas orientativas, sin extracción histórica CSV disponible en el ZIP | Confirmar formato, delimitador, codificación, nulos, fecha de ingesta, lote, esquemas y conteos con Josue |
| Catálogos | PDF pide conversión XLSX a CSV antes del crawler; diagrama la ubica en ingesta | Conversión local lista; coordinar responsable y rutas S3 con Josue, preservando los XLSX originales |
| Meta de tienda futura | XLSX tiene 151 tiendas distintas; histórico tiene 150. `BOG025` aparece solo con meta de septiembre de 2026 | No incluirla en Gold antes de validar las novedades del lote 03 en la demostración |
| Gold y serving | Diagrama usa `fact_ventas`, `fact_pagos`, `fact_metas`, `dim_canal`, `dim_tienda_horario`; prompt propone otros nombres | Acordar contrato con Juan David. No asumir que todos los hechos atómicos se cargarán a Neon |

## Plan por etapas y evidencia de aceptación

### 1. Entorno y contrato de entrada

1. Iniciar y comprobar Docker Linux; descargar la imagen oficial de Glue 5.0 previa autorización del cambio de entorno y descarga.
2. Verificar Python, Java y Spark dentro del contenedor; ejecutar una lectura/escritura Parquet sintética, sin credenciales AWS ni datos originales.
3. Inspeccionar el esquema real del dump con `pg_restore` 16 o superior, sin restaurarlo sobre Neon ni ejecutar código del material de referencia.
4. Coordinar una restauración local aislada o recibir extracción de Landing de Josue para las 14 tablas. La implementación productiva de extracción sigue siendo responsabilidad de Josue.
5. Revisar hojas, encabezados y tipos de los tres XLSX; registrar contrato y problemas de representación.

### 2. Bronze prioritario para el 30 de noviembre

1. Implementar primero una fuente pequeña con esquema real confirmado y pruebas sintéticas.
2. Leer Landing de forma inmutable y escribir Parquet particionado por `fuente` y `lote`.
3. Agregar las cinco columnas obligatorias del PDF, página 10: `_origen` (`neon` o `archivo`), `_fuente`, `_lote`, `_fecha_ingesta`, `_hash_registro`.
4. Definir hash determinista del contenido de negocio, con orden de campos, tratamiento de nulos, decimales y fechas documentado; excluir metadatos variables de ejecución. Verificar equivalencia entre representaciones cuando corresponda.
5. Preservar claves compuestas, precisión decimal y ceros significativos. No deduplicar ventas en Bronze ni descartar errores silenciosamente.
6. Definir publicación idempotente por fuente/lote, con validación antes de dar la salida por completa. Probar repetición y recuperación ante fallos.
7. Extender a las 14 tablas del esquema `retail` y catálogos según el contrato de ingesta.
8. Entregar esquemas, conteos de entrada/salida/errores, pruebas de Parquet y evidencia local. Coordinar evidencia en S3/Athena con Josue: una prueba local no demuestra integración AWS.

### 3. Silver y lotes 01/02 para el 2 de diciembre

- Mapear nombres CSV y camelCase de JSONL. Expandir `detalle` y `pagos` por separado, propagando `cod_tienda + prefijo + numero`.
- Tipar y estandarizar; trabajar en `America/Bogota`; validar DANE contra DIVIPOLA.
- Distinguir duplicados exactos, versiones distintas, cancelaciones y registros tardíos. Definir desempates deterministas y semántica de reemplazo de hijos antes de deduplicar.
- Documentar nulabilidad legítima y reglas de cuarentena; verificar integridad referencial, decimales, claves y conteos por capa.
- Usar particiones `anio/mes` donde correspondan; demostrar que reprocesar un lote no agrega ventas duplicadas.

### 4. Gold, serving e integración

- Declarar grano y claves sustitutas. El diagrama establece ventas a nivel de línea, pagos a nivel de pago y metas por tienda/mes.
- Construir dimensión fecha propia con festivos, dimensiones desnormalizadas y horarios. El diagrama propone SCD tipo 1; tipo 2 aparece como bonificación.
- Anonimizar el identificador de cliente con hash antes de Gold; no publicar documentos o contactos de clientes.
- Conservar el modelo atómico en Parquet; preparar para Neon `dw` dimensiones, metas y agregados útiles para la API, según el diagrama y el contrato con Juan David.
- Validar ventas netas, facturas, ticket, unidades/ticket, rankings total y por m², geografía, horarios, canales, pagos, día/hora, festivos, metas, categorías, marcas y marca propia. Definir fórmulas y comportamiento con filtros antes de afirmar resultados.
- Evitar uniones entre hechos de distinta granularidad que multipliquen importes; no sumar conteos de facturas entre categorías sin demostrar que es válido.
- Coordinar con Josue carga idempotente, TLS, secretos y control de lotes. Probar fallos/reintentos con orquestación a demanda y registro de éxito solo tras completar la carga.

### 5. Demostración del 9 de diciembre

- Preparar soporte del lote 03 con datos sintéticos independientes. No leer ni cargar sus registros antes de la demostración.
- Reunir evidencias, documentación y contribuciones individuales; verificar integración con API y tablero.
- Despliegue/destrucción Terraform y presupuesto corresponden a coordinación del equipo; esta revisión no autoriza `apply`, `destroy` ni jobs de pago.

## Validación y seguimiento

En cada implementación ejecutar `uv run ruff check .`, `uv run ruff format --check .` y `uv run pytest`, además de pruebas Spark en el runtime acordado. Registrar comandos, versiones, resultados y limitaciones reales.

No modificar componentes de compañeros sin coordinación. Commits, pushes y apertura de PR requieren autorización de Luis. Este documento es un plan local revisable; no equivale a aceptación por el equipo ni a finalización de las etapas.

## Referencias técnicas

- [Versiones de AWS Glue](https://docs.aws.amazon.com/glue/latest/dg/release-notes.html): Glue 5.0 corresponde a Spark 3.5.4, Python 3.11 y Java 17.
- [Desarrollo local oficial](https://docs.aws.amazon.com/glue/latest/dg/develop-local-docker-image.html): imagen `public.ecr.aws/glue/aws-glue-libs:5`; al menos 7 GB de espacio. Pendiente descarga y prueba.
- [Ejemplo de matiastulli](https://github.com/matiastulli/aws-terraform-glue-iceberg-medallion) y [ejemplo de cleberzumba](https://github.com/cleberzumba/medallion-scd-aws-glue-iceberg): referencias consultadas de Medallion/Iceberg, no requisitos adicionales ni código adoptado.
- [Tutorial de AJTeaches](https://www.ajteaches.dev/posts/distributed-pipeline-with-apache-spark-and-aws-glue): referencia de flujo Spark/Glue con otro conjunto de datos; no sustituye los requisitos Ceiba.
- [Video facilitado](https://www.youtube.com/watch?v=CYZ3ZjXdQP8): no fue posible recuperar su contenido; revisión pendiente, sin conclusiones atribuidas al video.
