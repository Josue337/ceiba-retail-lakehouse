# Gold, Neon DW y API - Entrega técnica

## 1. Responsabilidades

- Data Engineering: Juan David Guzman Perez.
- Cloud Engineering y administración Neon: Josue.
- Estado: implementación y validación local parcial.
- Publicación real: no autorizada.

## 2. Revisiones de código

- 11333a8: modelo dimensional y vistas.
- e95c2eb: transformaciones Gold.
- 586aa77: cargador y publicación transaccional.
- 2a6524b: función SQL y endpoint API.
- 6bd8330: evidencia de integración local.

La revisión 2a6524b contiene acumulativamente
las cuatro migraciones y el cargador.

## 3. Migraciones

Ejecutar en el siguiente orden:

1. sql/migrations/001_dimensional_model.sql
2. sql/migrations/002_analytical_views.sql
3. sql/migrations/003_warehouse_staging.sql
4. sql/migrations/004_api_functions.sql

Resultados estructurales esperados:

- 8 dimensiones.
- 4 tablas de hechos.
- 2 tablas de control.
- 12 tablas staging.
- 10 vistas analíticas.
- 1 función SQL para la API.

Las cuatro migraciones pasaron en PostgreSQL 17.12.
Neon reporta PostgreSQL 18.7.

### Ejecución propuesta para el administrador

NO EJECUTAR hasta aprobar la revisión de seguridad,
confirmar el destino y verificar el estado del esquema.

Desde la raíz del repositorio, en una copia revisada
de la revisión 2a6524b, utilizar psql con un servicio
de conexión administrativo configurado de forma segura:

    for migration in \
      sql/migrations/001_dimensional_model.sql \
      sql/migrations/002_analytical_views.sql \
      sql/migrations/003_warehouse_staging.sql \
      sql/migrations/004_api_functions.sql
    do
      psql -X "service=ceiba_dw_admin" \
        -v ON_ERROR_STOP=1 \
        -f "$migration" || break
    done

El servicio ceiba_dw_admin es un nombre propuesto.
Debe configurarse fuera del repositorio, con TLS
verify-full y channel_binding=require.

Las migraciones tienen transacciones independientes.
No son reejecutables automáticamente.
Si una falla, detenerse y revisar el estado alcanzado.

## 4. Conteos preliminares

| Tabla | Conteo previsto o máximo preliminar |
|---|---:|
| dim_fecha | 730 |
| dim_hora | 1440 |
| dim_tienda | 150 |
| dim_producto | 3465 |
| dim_cliente | 125261 |
| dim_canal | 4 |
| dim_medio_pago | 7 |
| dim_horario_tienda | 1246 |
| fact_factura | 728875 |
| fact_ventas | 2662441 |
| fact_pagos | 756721 |
| fact_metas | 3600 |

Los conteos operativos son preliminares y dependen
de deduplicación, referencias y reglas Silver.

Los conteos de hechos son límites anteriores a
la consolidación definitiva.

BOG025 requiere validación referencial posterior.
No incorporar lote 03 antes de la demostración.

## 5. Capacidad de almacenamiento

Estimaciones preliminares, no medidas:

- DW e índices: 0.5 a 1 GB.
- Staging adicional: 0.4 a 0.8 GB.
- Capacidad operativa propuesta: 3 a 5 GB.

Confirmar capacidad y límites reales de Neon.
Medir tamaños con pg_total_relation_size.
Considerar WAL, MVCC, índices y crecimiento.

## 6. Permisos

Administrador:

- Ejecutar DDL y migraciones.
- Administrar propietarios y permisos.
- Configurar estados financieros aprobados.

ceiba_etl:

- USAGE sobre dw y dw_staging.
- SELECT, INSERT y DELETE sobre las 12 tablas
  dimensionales y de hechos.
- SELECT, INSERT y DELETE sobre las 12 tablas staging.
- SELECT e INSERT sobre dw.etl_publicaciones.
- USAGE sobre las secuencias necesarias.
- Sin CREATE ni administración de objetos.

ceiba_api:

- USAGE sobre dw.
- EXECUTE sobre:
  dw.sales_summary(date,date,text,text).
- Sin acceso directo a tablas de clientes.
- Sin acceso directo a tablas de hechos.
- Sin acceso a staging.
- Sin permisos de escritura.

La función utiliza SECURITY DEFINER y un search_path
restringido.

Revisar propietarios, membresías, permisos heredados
y default privileges antes de aplicar los grants.

Las cuatro migraciones no configuran por sí solas
todos los permisos ETL requeridos.

## 7. Publicación transaccional

Implementación:

- pipelines/gold/loader.py
- pipelines/gold/warehouse.py
- pipelines/gold/publication.py
- pipelines/gold/connection.py

Estrategia actual:

1. Validar autorización y estado de preparación.
2. Iniciar transacción PostgreSQL.
3. Adquirir advisory lock transaccional.
4. Consultar identidad de publicación.
5. Cargar staging mediante COPY.
6. Reemplazar tablas analíticas.
7. Validar conteos y agregados financieros.
8. Limpiar staging.
9. Registrar auditoría.
10. Confirmar transacción.

Un error revierte los cambios de datos de la
transacción y conserva la publicación anterior.

El avance de secuencias no se revierte necesariamente.

La reconciliación compara conteos y sumas de:

- Subtotal, descuento, IVA y total de facturas.
- Cantidad e importe de líneas.
- Valores de pagos.
- Metas comerciales.

La reconciliación global no sustituye la
reconciliación por factura.

El reemplazo completo requiere autorización.
El bloqueo es cooperativo entre publicadores.

Pendiente: distinguir publicación vigente de
publicaciones históricas y prevenir cargas antiguas.

## 8. Seudonimización HMAC

- Algoritmo: HMAC-SHA256.
- Longitud mínima: 32 bytes.
- Parámetro Python: secret.
- Tipo Python: bytes.
- Resultado: hexadecimal de 64 caracteres.
- Consumidor: Gold.
- Módulo: pipelines/gold/customers.py.

Identidad de entrada:

- tipo_documento.
- numero_documento.

Serialización actual:

- Arreglo JSON de los dos componentes.
- Separadores compactos.
- ensure_ascii=False.
- Codificación UTF-8.
- Si un componente es NULL, devuelve NULL.

No se aplican trim, cambios de mayúsculas,
eliminación de ceros ni normalización Unicode
adicional en la función HMAC.

La dimensión cliente rechaza hashes NULL y
verifica unicidad.

Propuesta pendiente de aprobación:

- Secreto independiente en AWS Secrets Manager.
- Nombre: ceiba-retail-lakehouse/dev/customer-hmac.
- Valor de clave codificado en Base64.
- Decodificación estricta a bytes en Gold.
- Acceso IAM exclusivo del consumidor Gold.
- Registrar versión del secreto, nunca su valor.

La recuperación segura todavía no está implementada.
La UDF distribuye la clave a los workers Spark.
Revisar protección del runtime y rotación de clave.

HMAC proporciona seudonimización, no anonimización
irreversible garantizada.

## 9. API

Endpoint:

GET /sales/summary

Filtros:

- startDate
- endDate
- city
- storeId

Indicadores:

- totalSales
- invoiceCount
- averageTicket
- customerCount

La API ejecuta exclusivamente la función analítica
dw.sales_summary(date,date,text,text).

No necesita leer directamente las vistas internas.

La política de estados de venta debe estar aprobada
antes de habilitar indicadores reales.

## 10. Evidencias

docs/evidence/gold-api-local-integration.json

Resultados locales observados:

- Cuatro migraciones aprobadas.
- Carga de las 12 tablas aprobada.
- Idempotencia secuencial aprobada.
- Rollback intencional aprobado.
- Limpieza de staging aprobada.
- Consulta analítica local aprobada.
- Acceso directo a clientes denegado.
- Siete pruebas unitarias API aprobadas.

Comparación Silver entre lotes:

- Cinco casos sintéticos aprobados en Glue 5.0 local.
- Resumen de comparación aprobado.

No constituyen una validación de producción.

## 11. Bloqueos pendientes

- Bronze incremental publicado en AWS.
- Manifiestos definitivos de lotes 01 y 02.
- Reglas incrementales verificadas en LEEME.md.
- Selección definitiva de familias Silver.
- Política financiera de estados.
- Semántica de timestamps de origen.
- Validación completa de transformaciones Spark.
- Identidad inmutable de publicación.
- Prevención de publicaciones antiguas.
- Autorización de carga inicial completa.
- Capacidad y permisos efectivos Neon.
- Recuperación segura de HMAC.
- Compatibilidad TLS desde Glue y Lambda.
- Integración real dashboard/API.

No se autoriza despliegue AWS, modificación de Neon
ni procesamiento del lote 03 mediante este documento.

## 12. Actualización de almacenamiento

Evidencia: docs/evidence/gold-storage-benchmark.json
Commit: 5dd78bf.

Mediciones locales PostgreSQL 17.12:

- Base inicial: 9279155 bytes.
- DW: 753664 bytes.
- Índices DW: 557056 bytes.
- Staging: 196608 bytes.
- Registros analíticos iniciales: 12.
- Registros sintéticos del benchmark: 800000.
- Base durante benchmark: 134903475 bytes.
- Rollback y limpieza: aprobados.

Proyección de las cuatro tablas principales:

| Escenario | DW MiB | Staging MiB | Total MiB |
|---|---:|---:|---:|
| Histórico | 611.00 | 376.88 | 987.88 |
| Histórico + 01 + 02 | 685.75 | 423.49 | 1109.24 |

Con margen ilustrativo del 30%: 1442.01 MiB.

Esta proyección sustituye la estimación inicial
como referencia preliminar de almacenamiento.
No incluye todas las dimensiones ni el coste
completo de reemplazar una publicación existente.

La capacidad de Neon gratuito es un posible
bloqueante pendiente de confirmación.

## 13. Política financiera provisional

Josue reportó los siguientes resultados históricos:

| Estado | Facturas | Importe COP |
|---|---:|---:|
| E | 641718 | 97992790903.30 |
| A | 6528 | 997948472.33 |
| Total | 648246 | 98990739375.63 |

Regla autorizada exclusivamente para pruebas locales:

- E: incluir en indicadores de ventas.
- A: conservar para trazabilidad, excluir de ventas.

Prueba local:

- Estado A: 0 ventas y 0 facturas.
- Estado E: 50000 COP y 1 factura.
- Rollback: aprobado.

Interpretación definitiva pendiente de contrastar
con restricciones OLTP y transiciones incrementales.

## 14. Seguridad API verificada localmente

Función: dw.sales_summary(date,date,text,text).

- Propietario local: ceiba_admin.
- Modalidad: SECURITY DEFINER.
- Volatilidad: STABLE.
- Lenguaje: plpgsql.
- search_path: pg_catalog, pg_temp.
- EXECUTE: ceiba_admin y ceiba_api.
- PUBLIC: sin EXECUTE en la ACL observada.

Definición SQL completa:
sql/migrations/004_api_functions.sql

Para producción se propone un propietario dedicado
con privilegios mínimos, pendiente de aprobación.

Verificar permisos efectivos, membresías y
default privileges antes de publicar la API.

## 15. Contrato HMAC aprobado para desarrollo local

- Secreto: ceiba-retail-lakehouse/dev/customer-hmac.
- Clave aleatoria de exactamente 32 bytes.
- Codificación Base64 canónica.
- Terraform administra únicamente metadatos.
- Gold recibe secret como bytes.
- Módulo: pipelines/gold/hmac_secret.py.

Implementación adicional:

- Recuperación por VersionId explícito.
- Verificación de versión recibida.
- Validación estricta de Base64 y longitud.
- SecretString Base64 directo, pendiente de
  confirmar este formato con Cloud Engineering.

Pruebas locales con cliente simulado: aprobadas.

La misma identidad serializada y la misma clave
producen el mismo hash entre ejecuciones.

Una rotación cambia los hashes y requiere
reconstrucción o migración coordinada.

Nunca registrar la clave ni su representación Base64.
Registrar únicamente su versión cuando corresponda.

Pendiente: integración con el ejecutor Gold y
validación del runtime real.

## 16. Validación integral Gold con Spark

Fecha: 2026-12-02.
Entorno: AWS Glue 5.0 local mediante Docker.
Revisión base: f17fa34.
Pruebas: tests/test_gold_pipeline.py.

Resultados:

- 3 pruebas aprobadas en 58.26 segundos.
- Ruff aprobado sobre 104 archivos.
- 8 dimensiones y 4 tablas de hechos.
- dim_fecha: 730 registros.
- dim_hora: 1440 registros.
- Otras dimensiones: 1 registro por tabla.
- Tablas de hechos: 1 registro por tabla.
- HMAC consistente entre cliente y factura.
- Identificadores originales excluidos de dim_cliente.
- Conversión UTC a America/Bogota aprobada.
- Reconciliación sintética de 50000 COP aprobada.
- Meta sin referencia detectada.
- Rechazo de Silver no aprobado verificado.
- Gold conserva publication_ready=False.

La protección contra reintentos históricos también
pasó su prueba aislada.

Limitaciones:

- Datos exclusivamente sintéticos.
- Sin publicación real de Silver o Gold.
- Sin modificación de Neon.
- Sin procesamiento del lote 03.
- Semántica temporal de origen pendiente.
- Orden definitivo de publicaciones pendiente.
