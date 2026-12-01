# Ceiba Retail — Serverless API

## Responsable

Juan David Guzmán Pérez — Full Stack Engineer y Data Engineer.

## Objetivo

Proporcionar una API REST para consultar los indicadores comerciales del proyecto Ceiba Retail Lakehouse.

## Tecnologías

- Python 3.11
- AWS Lambda (despliegue pendiente)
- Amazon API Gateway (integración pendiente)
- Neon PostgreSQL DW (conexión pendiente)
- uv
- Pytest
- Ruff

## Arquitectura prevista

Neon DW → AWS Lambda → API Gateway → Dashboard Next.js.

## Estructura del backend

| Archivo | Responsabilidad |
|---|---|
| `__init__.py` | Inicialización del paquete Python. |
| `handler.py` | Procesamiento de solicitudes HTTP. |
| `responses.py` | Construcción de respuestas JSON. |
| `sales.py` | Gestión de indicadores comerciales. |

## Endpoints

| Método | Ruta | Descripción |
|---|---|---|
| GET | /health | Verifica el funcionamiento de la API. |
| GET | /sales/summary | Devuelve los indicadores comerciales simulados. |

### Indicadores comerciales

- `totalSales`: ventas totales en COP.
- `invoiceCount`: cantidad de facturas.
- `averageTicket`: valor promedio por factura.
- `customerCount`: cantidad de clientes únicos.

## Configuración prevista de Lambda

- Runtime: Python 3.11.
- Handler: `backend.handler.lambda_handler`.
- Formato de eventos: API Gateway REST API v1, pendiente de confirmar con el responsable de infraestructura.

## Validación local

Ejecutar desde la raíz del repositorio:

    uv sync --locked
    uv run ruff check .
    uv run ruff format --check .
    uv run pytest tests/unit/test_api.py -v
    uv run pytest

## Resultados obtenidos

- Cuatro pruebas unitarias del backend aprobadas.
- Doce pruebas aprobadas en el proyecto.
- Dos pruebas de integración Bronze omitidas por requerir el contenedor de AWS Glue.
- Validación de Ruff exitosa.

## Limitaciones actuales

La API se encuentra en desarrollo local. Los indicadores utilizan valores simulados y no representan ventas reales.

Todavía no se han implementado filtros, autenticación, conexión con Neon DW ni despliegue en AWS.

## Próximos pasos

- Coordinar la configuración de API Gateway.
- Integrar el backend con Neon DW.
- Implementar filtros comerciales.
- Desplegar la función Lambda.
- Conectar la API con el dashboard.