# Inventario de API para Terraform

Responsable funcional: Juan David Guzmán Pérez. Coordinación de despliegue: Josué.

Base informada: `https://y7s7070fsb.execute-api.us-east-2.amazonaws.com/dev`.
Estado de referencia informado: Bronze 4.344.238, Silver 4.338.243 y Gold/Neon DW
4.274.472 registros, Silver y Gold en generación 1. Estos datos y la disponibilidad
remota quedan sujetos a verificación coordinada.

Todas las rutas de la tabla están implementadas en `backend/handler.py`.
«En Terraform» indica presencia en el código local del módulo y sus condiciones,
sin evidencia del estado aplicado.

| Método y ruta | Estado oficial informado | En Terraform local | Autenticación | Función SQL y migración | Módulo del dashboard |
|---|---|---|---|---|---|
| GET /health | Confirmada | Siempre | Pública | Ninguna | Salud operativa |
| GET /sales/summary | Confirmada | `analytical_routes_enabled` | AWS_IAM + SigV4 | `dw.sales_summary`, 004 | Resumen y KPI |
| GET /sales/temporal | Por verificar | Analíticas habilitadas y `summary_only=false` | AWS_IAM + SigV4 | `dw.sales_temporal`, 005 | Análisis temporal |
| GET /sales/geography | Por verificar | Analíticas habilitadas y `summary_only=false` | AWS_IAM + SigV4 | `dw.sales_geography`, 006 | Geografía y tiendas |
| GET /sales/customers | Por verificar | Analíticas habilitadas y `summary_only=false` | AWS_IAM + SigV4 | `dw.customer_analytics`, 007 | Clientes |
| GET /sales/products | Por verificar | Analíticas habilitadas y `summary_only=false` | AWS_IAM + SigV4 | `dw.product_analytics`, 008 | Productos |
| GET /sales/payments | Por verificar | Analíticas habilitadas y `summary_only=false` | AWS_IAM + SigV4 | `dw.payment_analytics`, 009 | Pagos y conciliación |
| GET /sales/targets | Por verificar | Analíticas habilitadas y `summary_only=false` | AWS_IAM + SigV4 | `dw.target_analytics`, 010 | Metas |
| GET /lakehouse/status | Por verificar | Analíticas habilitadas y `summary_only=false` | AWS_IAM + SigV4 | `dw.lakehouse_status()`, 011 | Monitoreo del lakehouse |
| GET /sales/filters | Por verificar | Analíticas habilitadas y `summary_only=false` | AWS_IAM + SigV4 | `dw.dashboard_filters()`, 012 | Catálogo global de filtros |

El dashboard usa las rutas equivalentes con prefijo `/api` de Next.js para los
nueve contratos de datos. El proxy de Next.js implementa autenticación por invitación, firma SigV4 y credenciales temporales mediante OIDC de Vercel. La integración oficial está pendiente de configuración y validación coordinada. Consultar [la documentación del frontend](../frontend/README.md).

## Solicitudes y códigos HTTP

Resumen, temporal, geografía, clientes, productos, pagos y metas comparten
cuatro parámetros de consulta opcionales. Las funciones SQL reciben
`(date, date, text, text)` en ese orden. Los filtros se combinan con AND.

| Parámetro | Tipo y restricciones |
|---|---|
| `startDate` | Cadena, fecha válida exacta `YYYY-MM-DD`, límite inferior inclusivo |
| `endDate` | Cadena, fecha válida exacta `YYYY-MM-DD`, límite superior inclusivo |
| `city` | Cadena, 1–100 caracteres tras recortar espacios, sin NUL, igualdad con municipio |
| `storeId` | Cadena, 1–100 caracteres tras recortar espacios, sin NUL, igualdad con código de tienda |

Si se envían ambas fechas, `startDate <= endDate`. El filtro omitido queda abierto.
Los siete endpoints devuelven `400` por fechas inválidas, filtro desconocido,
vacío o repetido. `/sales/filters` y `/lakehouse/status` devuelven `400` ante
cualquier parámetro. `/health` carece de parámetros funcionales e ignora el query.

| Rutas | Respuestas del handler |
|---|---|
| Salud | `200` |
| Las siete rutas analíticas, catálogo y monitoreo | `200` con los esquemas siguientes, `400` con `{"error":"..."}` por solicitud inválida y `503` con `{"error":"..."}` por indisponibilidad del secreto, base de datos, función o respuesta |
| Método o ruta desconocidos | `404` con `{"error":"Not found"}` cuando el evento llega a Lambda |

El handler responde con `Content-Type: application/json`. API Gateway aplica la
autorización antes de invocar Lambda y puede devolver `403` por autorización,
firma o ruta, `429` por throttling y `5xx` por errores de integración. Estos
errores de Gateway tienen su propio formato.

## Respuestas 200

Los bloques son ejemplos JSON **sintéticos**. Los importes en COP, porcentajes y
cantidades se devuelven como números JSON, los conteos como enteros y las listas
sin filas como `[]`. Los campos anulables se describen en cada ruta.
Las fechas y horas de venta provienen de las dimensiones de Gold en
`America/Bogota`. El timestamp operativo de monitoreo lleva desplazamiento.
Los cálculos monetarios usan `NUMERIC` en PostgreSQL y `Decimal` para los
promedios monetarios calculados en Python. El contrato conserva números para
Next.js, donde `number` tiene el límite de precisión de IEEE 754.
Las siete funciones analíticas consultan `dw.estados_venta_aprobados` y
`dw.etl_publicaciones` antes de calcular indicadores.

### GET /health

```json
{"status":"ok","service":"ceiba-retail-api","version":"0.1.0"}
```

### GET /sales/summary

Importe y ticket medio de cabecera aprobada, conteo de facturas y clientes
identificados distintos. Un filtro sin coincidencias devuelve los cuatro valores
en cero. Origen interno: `dw.vw_facturas_analiticas`.

```json
{"totalSales":120.35,"invoiceCount":1,"averageTicket":120.35,"customerCount":1}
```

### GET /sales/temporal

Cada lista agrupa el mismo universo de cabeceras aprobadas por fecha, mes, hora
(0–23) o día ISO (lunes 1 a domingo 7) y hora. Origen: `dw.vw_facturas_analiticas`.

```json
{"daily":[{"date":"2026-07-01","sales":120.35,"invoiceCount":1}],"monthly":[{"month":"2026-07","sales":120.35,"invoiceCount":1}],"hourly":[{"hour":22,"sales":120.35,"invoiceCount":1}],"heatmap":[{"weekday":3,"hour":22,"sales":120.35,"invoiceCount":1}]}
```

### GET /sales/geography

Una fila por tienda con facturas que coinciden, ordenada por ventas descendentes
y código. Pueden ser nulos `city`, `department`, `region`, `latitude`,
`longitude`, `areaM2` y `salesPerM2`. Origen: `dw.vw_facturas_analiticas` y
`dw.dim_tienda`.

```json
{"stores":[{"storeId":"SYN-01","storeName":"Tienda sintética","municipalityCode":"11001","city":"Ciudad sintética","department":null,"region":null,"storeFormat":"Urbano","latitude":null,"longitude":null,"areaM2":null,"sales":120.35,"invoiceCount":1,"averageTicket":120.35,"salesPerM2":null}]}
```

### GET /sales/customers

Resume cabeceras aprobadas con cliente identificado. La recurrencia cuenta
clientes con dos compras o más. Los segmentos son `1`, `2-3`, `4-6` y `7+`.
La ciudad representa la ubicación de la tienda como «municipio / departamento».
Clientes distintos de meses o ciudades pueden solaparse. Origen:
`dw.vw_facturas_analiticas`.

```json
{"summary":{"customerCount":1,"invoiceCount":1,"sales":120.35,"recurrentCount":0,"recurrenceRate":0,"averageFrequency":1,"averageTicket":120.35,"averageSpend":120.35},"frequency":[{"segment":"1","customerCount":1,"invoiceCount":1,"sales":120.35}],"monthly":[{"month":"2026-07","customerCount":1,"invoiceCount":1,"sales":120.35}],"cities":[{"city":"Ciudad sintética / Sin departamento","customerCount":1,"invoiceCount":1,"sales":120.35}]}
```

### GET /sales/products

Ventas a grano de línea en facturas aprobadas. `units` cuenta cantidades
`UND`; `quantities` agrupa cantidades por unidad de medida. Pueden ser nulos
`privateLabelShare` sin ventas positivas, `brandCode`, `brand` y `category`
en productos, e `isPrivateLabel`. El cliente también acepta `categoryCode` y
`unitOfMeasure` nulos. Los segmentos de marca son `private`, `other` y
`unknown`. Origen: `dw.fact_ventas`, `dw.dim_producto`, `dw.fact_factura`,
`dw.dim_fecha` y `dw.dim_tienda`.

```json
{"summary":{"sales":120.35,"invoiceCount":1,"productCount":1,"units":1,"unitsPerTicket":1,"privateLabelSales":0,"privateLabelShare":0},"categories":[{"categoryCode":"SYN","category":"Ejemplo","sales":120.35,"productCount":1,"invoiceCount":1}],"brands":[{"brandCode":null,"brand":"Sin marca","sales":120.35,"productCount":1,"invoiceCount":1}],"products":[{"sku":"SYN-P","productName":"Producto sintético","category":"Ejemplo","brand":null,"isPrivateLabel":false,"unitOfMeasure":"UND","quantity":1,"sales":120.35,"invoiceCount":1}],"quantities":[{"unitOfMeasure":"UND","quantity":1}],"privateLabels":[{"segment":"other","sales":120.35,"productCount":1}]}
```

### GET /sales/payments

`summary.invoiceCount` cuenta facturas con pagos. La conciliación cubre todas
las cabeceras aprobadas, agrupa previamente los pagos por factura y devuelve
`difference = paymentAmount - invoiceAmount`. Las facturas sin pago también
pueden estar descuadradas si su total difiere de cero. `mainMethod` puede ser
nulo si no hay pagos y `share` puede ser nulo si el importe agregado es cero.
Origen: `dw.vw_facturas_analiticas`, `dw.fact_pagos` y `dw.dim_medio_pago`.

```json
{"summary":{"totalAmount":120.35,"paymentCount":1,"methodCount":1,"invoiceCount":1,"averagePayment":120.35,"mixedInvoiceCount":0,"mainMethod":{"code":"SYN","name":"Pago sintético","amount":120.35}},"methods":[{"code":"SYN","name":"Pago sintético","type":"Ejemplo","amount":120.35,"paymentCount":1,"invoiceCount":1,"averagePayment":120.35,"share":100}],"monthly":[{"month":"2026-07","code":"SYN","name":"Pago sintético","amount":120.35,"paymentCount":1}],"reconciliation":{"invoiceCount":1,"invoiceAmount":120.35,"paymentAmount":120.35,"difference":0,"missingPaymentCount":0,"mismatchedInvoiceCount":0}}
```

### GET /sales/targets

Ventas aprobadas y metas a grano tienda/mes. Solo se comparan meses completos
con una meta positiva, sin prorrateo. Estados: `achieved`, `below_target`,
`no_target`, `partial_period`. Campos anulables: `achievement`, `gap`,
`target`, `city` y las fechas de `scope`. Origen: `dw.fact_factura`,
`dw.fact_metas`, `dw.dim_fecha` y `dw.dim_tienda`.

```json
{"summary":{"totalTarget":100,"comparableSales":120.35,"totalSales":120.35,"salesWithoutTarget":0,"achievement":120.35,"gap":20.35,"storeCount":1,"achievedStoreCount":1,"belowTargetStoreCount":0,"noTargetStoreCount":0,"partialStoreCount":0,"comparableStoreMonths":1,"missingTargetStoreMonths":0,"partialStoreMonths":0},"monthly":[{"month":"2026-07","target":100,"comparableSales":120.35,"totalSales":120.35,"comparableStores":1,"missingTargetStores":0,"partialMonth":false,"achievement":120.35}],"stores":[{"storeId":"SYN-01","storeName":"Tienda sintética","city":"Ciudad sintética","target":100,"comparableSales":120.35,"totalSales":120.35,"invoiceCount":1,"comparableMonths":1,"missingTargetMonths":0,"partialMonths":0,"achievement":120.35,"gap":20.35,"status":"achieved"}],"details":[{"storeId":"SYN-01","storeName":"Tienda sintética","city":"Ciudad sintética","month":"2026-07","target":100,"sales":120.35,"invoiceCount":1,"validTarget":true,"partialMonth":false,"comparable":true,"achievement":120.35,"gap":20.35,"status":"achieved"}],"scope":{"startDate":"2026-07-01","endDate":"2026-07-31","completeMonthsOnly":true,"hasPartialMonths":false,"targetProration":false}}
```

### GET /lakehouse/status

Inventario de 12 tablas, tipo `dimension` o `fact`. Compara conteos con la
publicación más reciente por fecha e ID en `dw.etl_publicaciones` y lista hasta
diez publicaciones. `latestPublication`, `publishedRows`, `difference` y
`matchesPublication` admiten nulo. `rowCounts` mapea tablas a conteos.
También consulta `dw.estados_venta_aprobados`. Ejemplo con inventario abreviado:

```json
{"checkedAt":"2026-07-02T10:00:00+00:00","summary":{"dimensionCount":8,"factCount":4,"tableCount":12,"totalRows":0,"dimensionRows":0,"factRows":0,"matchingTables":1,"mismatchedTables":0,"unverifiedTables":11,"publicationCount":1},"inventory":[{"tableName":"fact_factura","tableType":"fact","rowCount":0,"publishedRows":0,"difference":0,"matchesPublication":true}],"latestPublication":{"executionId":"00000000-0000-4000-8000-000000000001","publishedAt":"2026-07-02T09:00:00+00:00"},"publications":[{"executionId":"00000000-0000-4000-8000-000000000001","publishedAt":"2026-07-02T09:00:00+00:00","rowCounts":{"fact_factura":0}}],"approvedSalesStates":["E"]}
```

### GET /sales/filters

Ciudades distintas, no vacías, ordenadas; tiendas ordenadas por nombre y código,
con `city` anulable. Origen: `dw.dim_tienda`.

```json
{"cities":["Ciudad sintética"],"stores":[{"id":"SYN-01","name":"Tienda sintética","city":"Ciudad sintética"}]}
```

## Configuración y permisos para Josué

- API Gateway REST regional en `us-east-2`, stage `dev`, integración Lambda
  proxy v1 `aws_proxy` con invocación POST y permiso `lambda:InvokeFunction`
  para `apigateway.amazonaws.com` limitado a cada ARN stage/GET/path.
  Habilitar el mapa completo con `analytical_routes_enabled=true` y
  `summary_only=false`. El modo `summary_only=true` conserva salud y resumen.
- En las nueve rutas de datos, asignar al futuro rol firmante del proxy
  únicamente `execute-api:Invoke` para los GET autorizados. La salud queda
  pública y funciona sin permisos de DW.
- Publicar ZIP aprobado con tamaño y SHA-256, manifiesto, dependencias y CA del
  paquete. Validar Python 3.11 y `backend.handler.lambda_handler`. Configurar
  `NEON_API_SECRET_ID` con el ARN autorizado y `NEON_CA_PATH` con la ruta del
  certificado empaquetado. Asegurar conectividad TLS a Neon y Secrets Manager.
- El rol de Lambda requiere `secretsmanager:GetSecretValue` para el secreto
  API vigente y permisos CloudWatch para escribir en su grupo. Confirmar
  `kms:Decrypt` restringido a la clave correspondiente si se utiliza una
  clave KMS administrada por el equipo. El secreto incluye `host`, `port`
  (5432), `dbname` (`ceiba_dw`), `username` (`ceiba_api`), `password`,
  `sslmode` (`verify-full`) y `channel_binding` (`require`).
- Permisos DW por ruta de datos: `CONNECT` a `ceiba_dw`, `USAGE` sobre
  `dw` y `EXECUTE` sobre la función de su fila. La migración 014 lista los
  nueve grants; omitir privilegios directos de tablas, vistas, secuencias y
  staging para `ceiba_api`. Las funciones usan `SECURITY DEFINER` con
  `search_path` restringido. Validar la política de estados aprobados que
  excluye anuladas y la presencia de una publicación antes de habilitar rutas.
- Confirmar latencia y tamaño de respuesta con datos representativos antes de
  habilitar el dashboard. Productos y metas responden con colecciones sin
  paginación, y monitoreo cuenta las 12 tablas. El backend usa 10 s para
  conexión y 10 s para sentencia, Lambda declara 25 s y el proxy de Next.js
  usa 15 s en los módulos analíticos. Registrar la verificación coordinada de
  rutas, autenticación y conciliación con `scripts.d234_check_api` después de
  la activación autorizada.
