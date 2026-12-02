# Ceiba Retail Lakehouse

Proyecto académico de ingeniería de datos y analítica para una cadena de retail
ficticia de Colombia. Procesa el histórico y los lotes incrementales, publica
un modelo dimensional en PostgreSQL y sirve indicadores de ventas mediante una
API REST.

## Segundo avance académico · 2 de diciembre de 2026

El [PR #18](https://github.com/Josue337/ceiba-retail-lakehouse/pull/18) está
integrado en `main`. La evidencia versionada registra el procesamiento del
histórico y de los lotes 01 y 02 hasta Silver, la publicación de Gold en Neon DW
y la conciliación de la API con SQL independiente.

| Etapa | Resultado documentado | Evidencia |
| --- | --- | --- |
| Landing histórico y catálogos | 3.872.647 registros en 17 archivos CSV, conciliados con Athena | [Estado del proyecto](PROJECT_STATUS.md#landing-reconciliation-milestone--2026-11-29) |
| Landing incremental | 279.111 registros raíz en 6 archivos originales de los lotes 01 y 02 | [Validación de Landing](docs/evidence/incremental-landing-validation.json) |
| Bronze | 3.872.647 filas del histórico y catálogos, más 236.279 del lote 01 y 235.312 del lote 02. Total de 4.344.238 filas antes de Silver | [Validación de Bronze](docs/evidence/bronze-incremental-validation.json) |
| Silver | 4.338.243 registros publicados en 17 tablas y 72 archivos. Glue completó la ejecución en 1.223 s | [Manifiesto del release](docs/evidence/d22-release.json) · [Validación D22](docs/evidence/d22-gold-activation.json) |
| Gold y Neon DW | 4.274.472 filas en 12 tablas del modelo dimensional. Glue completó la ejecución en 340 s | [Validación D22](docs/evidence/d22-gold-activation.json) |

Landing cuenta los registros raíz del lote 02. Bronze normaliza sus detalles de
factura y pagos anidados en filas independientes.

## Arquitectura

```mermaid
flowchart LR
    oltp["Neon PostgreSQL OLTP"] --> landing["Amazon S3 · Landing"]
    lots["Lotes 01 y 02"] --> landing
    catalogs["Catálogos de referencia"] --> landing
    landing --> bronze["Bronze · AWS Glue y S3"]
    bronze --> silver["Silver · AWS Glue y S3"]
    silver --> gold["AWS Glue · Gold"]
    gold --> dw["Neon PostgreSQL · Data Warehouse"]
    gold --> receipt["Amazon S3 · Recibo de Gold"]
    silver -.-> control["Amazon DynamoDB · Control de publicación"]
    gold -.-> control
    dw --> lambda["AWS Lambda · Backend"]
    lambda --> api["Amazon API Gateway · REST"]
    api -.-> dashboard["Dashboard Next.js · Integración pendiente"]
```

Los recursos de AWS se gestionan con Terraform en `us-east-2`. Glue ejecuta
las transformaciones con PySpark y Athena se usó para conciliar Landing. Silver
consume artefactos Bronze con versiones fijadas. Gold carga el modelo de forma
transaccional y la verificación D22 concilió el recibo de PostgreSQL, el recibo
versionado de S3 y los registros `CURRENT` y `RUN` de DynamoDB en la
generación 1. [Procedimiento D22](docs/architecture/d22-gold-activation.md) ·
[Control de publicación](docs/architecture/etl-publication-control.md)

### Calidad de datos

- Landing conserva los archivos originales. Silver deduplica por claves de
  negocio y valida la integridad de las familias de factura y la conciliación
  monetaria con tipos decimales.
- La clave de factura es `cod_tienda + prefijo + numero`. Las líneas agregan
  `linea` a esa clave y los pagos agregan `secuencia`. Los clientes se
  identifican por `tipo_documento + numero_documento`.
- Gold deriva la fecha y la hora de negocio en `America/Bogota` a partir de
  las marcas temporales UTC de Bronze y seudonimiza la identidad del cliente
  con HMAC.
- Los indicadores de ventas incluyen únicamente facturas en estado `E`. El
  estado `A` se conserva para trazabilidad. Los pagos tienen su propia tabla
  de hechos para evitar multiplicar los importes de la factura en los cruces.

[Reglas Silver](docs/architecture/silver-materialization.md) ·
[Modelo y carga del DW](docs/architecture/gold-dw-handoff.md)

## Modelo dimensional en Neon DW

Filas conciliadas con el recibo de la publicación Gold de generación 1.
[Validación D22](docs/evidence/d22-gold-activation.json)

| Tabla | Tipo | Filas |
| --- | --- | ---: |
| `dim_fecha` | Dimensión | 730 |
| `dim_hora` | Dimensión | 1.440 |
| `dim_tienda` | Dimensión | 150 |
| `dim_producto` | Dimensión | 3.465 |
| `dim_cliente` | Dimensión | 122.367 |
| `dim_canal` | Dimensión | 4 |
| `dim_medio_pago` | Dimensión | 7 |
| `dim_horario_tienda` | Dimensión | 1.246 |
| `fact_factura` | Hecho | 727.721 |
| `fact_ventas` | Hecho | 2.658.236 |
| `fact_pagos` | Hecho | 755.506 |
| `fact_metas` | Hecho | 3.600 |

El tamaño lógico registrado para la base después de la carga fue de
668.590.080 bytes. El presupuesto mensual configurado en AWS era de USD 20 y
el cómputo de la ejecución Gold se estimó en USD 0,1665.
[Almacenamiento y costos registrados](docs/evidence/d22-gold-activation.json)

## API y dashboard

| Ruta validada en API Gateway | Resultado documentado |
| --- | --- |
| `GET /dev/health` | HTTP 200 con estado `ok` |
| `GET /dev/sales/summary` | `AWS_IAM`. HTTP 403 sin firma y HTTP 200 con firma SigV4 |

Del 1 de julio al 31 de agosto de 2026, el total de ventas, el número de
facturas, el ticket promedio y los clientes únicos coincidieron con una
consulta SQL independiente. El repositorio incluye el dashboard Next.js y sus
rutas de consulta al backend. Su integración con la API desplegada y su
publicación quedan para la entrega final.
[Validación de la API](docs/evidence/d22-gold-activation.json) ·
[Código del dashboard](frontend/src/app)

## Desarrollo local

Desde la raíz del repositorio, con Git, Python 3.11 y uv.

```bash
uv sync
uv run ruff check .
uv run ruff format --check .
uv run pytest
```

Los datos originales se mantienen fuera del repositorio. Mantén fuera de Git
las credenciales, los archivos transaccionales y el estado de Terraform.
[Instrucciones de ingeniería](AGENTS.md)

## Equipo y contribuciones

| Integrante | Contribuciones |
| --- | --- |
| Josue | Infraestructura AWS y Terraform, ingesta histórica e incremental, seguridad, despliegues de Glue y de la API, verificación operativa y control de costos. Tiene a cargo la orquestación final. |
| Juan David Guzman Perez | Mantenimiento de Bronze, transformaciones Silver y Gold, calidad de datos, modelo dimensional y publicación en Neon DW, backend REST, dashboard y pruebas funcionales. |
| Luis Vanegas | Contribución histórica a Bronze, incluida la ingesta desde Landing, la publicación en Parquet y la conciliación con Athena. |

[Matriz de responsabilidades](docs/architecture/team-responsibilities.md) ·
[Evidencia histórica de Bronze](docs/BRONZE_AWS_EVIDENCE.md) ·
[Guía de colaboración](CONTRIBUTING.md)

## Demostración final · 9 de diciembre de 2026

Quedan pendientes la orquestación con AWS Step Functions, la integración de
extremo a extremo, el dashboard público y la destrucción controlada de los
recursos con evidencia. El lote 03 se reserva para procesarlo durante la
demostración. [Estado y próximos hitos](PROJECT_STATUS.md)
