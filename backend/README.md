# API analítica de Ceiba Retail

El handler `backend.handler.lambda_handler` recibe eventos REST API Gateway
v1 y consulta funciones de solo lectura en PostgreSQL. El [inventario Terraform
y contratos](ENDPOINTS.md) describe las diez rutas, su disponibilidad informada
y la configuración que debe coordinar el equipo.

Para desarrollo con un DW local aislado, `uv run python -m backend.local_server`
sirve en `127.0.0.1:8000` y usa PostgreSQL en `127.0.0.1:55432`. Configure
`LOCAL_DW_PASSWORD` fuera del repositorio.

Pruebas dirigidas desde la raíz del proyecto:

```bash
uv run pytest tests/unit/test_{api,analytics_api,customer_api,product_api,payment_api,target_api,lakehouse_api,dashboard_catalog,backend_lambda_terraform,build_lambda_bundle}.py
```
