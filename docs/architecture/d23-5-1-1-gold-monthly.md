# D23.5.1.1 · Agregados mensuales en la publicación Gold

## Contrato y orden de publicación

La conexión del publicador diferencial en `pipelines/gold/execution.py`
ejecuta `dw_product_monthly.refresh_generation(p_generation bigint,
p_fingerprint text) RETURNS jsonb`. La función 016 exige READ COMMITTED,
reutiliza el bloqueo transaccional `2026120101` y coteja la generación y
la huella de CURRENT con el recibo y su propietario. Su resultado incluye
`status`, `generation`, `rows` y `months_rebuilt`.

1. Gold reclama el fencing existente, abre la transacción, toma el bloqueo
   y renueva la concesión. Comprueba CURRENT, predecesor y avance de Silver.
2. Prepara y verifica las entradas con el contrato vigente. Antes de escribir
   el DW, la misma interfaz SQL debe devolver `already_current` para el
   predecesor con el registro de cambios limpio.
3. Aplica las ocho dimensiones y luego los cuatro hechos por sus llaves
   naturales. Valida contenido, cardinalidad e importes exactos. Comprueba la
   fuente y la salida física según el protocolo vigente.
4. Escribe el recibo `dw.etl_publicaciones` y `dw.etl_gold_current`. La 016
   requiere ambos registros para refrescar la nueva generación.
5. Invoca la 016 con la nueva generación y huella desde el mismo cursor.
   Exige `incremental` o `rebuilt`, la generación solicitada y contadores
   válidos. La 016 actualiza agregados, CURRENT auxiliar y el registro de
   cambios. Gold vuelve a renovar el fencing y confirma PostgreSQL.
6. Después del COMMIT, el protocolo existente conserva y verifica el recibo
   de S3 y avanza DynamoDB. El staging físico puede preceder al COMMIT.
   PostgreSQL tiene su propia frontera de atomicidad y S3/DynamoDB mantienen
   su recuperación por recibo.

En `RECOVERED` y `ALREADY_PUBLISHED`, la integración exige
`already_current` bajo el bloqueo Gold. Si la llamada intenta inicializar
o reconstruir para satisfacer esa verificación, el publicador rechaza el
resultado y la transacción revierte esa escritura. La recuperación validada
reutiliza el propietario y el recibo persistidos, sin repetir la carga.
Las secuencias PostgreSQL pueden dejar huecos tras un rollback de inserciones.

## Habilitación y compatibilidad

El publicador diferencial acepta `monthly_aggregates_version="016"`.
El entry point distribuido obtiene ese valor de la variable del driver
`CUSTOMER_CEIBA_GOLD_MONTHLY_AGGREGATES`. Con la variable ausente se sigue
el flujo anterior sin consultas al esquema 016. Cualquier otro valor
configurado se rechaza. Una firma ausente, resultado incompatible,
generación inconsistente o pérdida del fencing abortan la transacción.
La opción pertenece a la configuración del release. La aprobación
persistida y sus argumentos siguen pasando por `verify_invocation`.

Una instalación vacía publica primero Gold con la opción deshabilitada.
La 016 inicializa la generación 1 sobre un CURRENT ya publicado con la
cola de cambios limpia. La carga inicial con los triggers ya instalados
ensuciaría esa cola. El backfill físico de generación 1 conserva su
protocolo separado.

## Evidencia local

PostgreSQL 18.6 en un clúster nuevo bajo `/tmp`, con socket Unix privado y
TCP deshabilitado. Las pruebas usaron registros sintéticos, S3 local o
simulado y DynamoDB en memoria. Reutilizaron los fixtures de Gold, la
auditoría independiente de la 016 y el rollback SQL de Juan.

- La generación 1 se publicó con 015 y se inicializó bajo `ceiba_etl`.
  La generación 2 corrigió agosto, anuló una factura de septiembre e
  incorporó una factura tardía de ese mes. Octubre conservó las mismas
  versiones de fila del agregado. La auditoría cotejó los importes,
  cantidades y facturas distintas contra los hechos aprobados.
- Las llaves existentes conservaron los identificadores de factura,
  línea y pago y sus referencias. Una publicación de laboratorio agregó
  una tienda y su meta, un producto y una factura con el mismo prefijo y
  número que otra tienda. Los identificadores nuevos fueron distintos.
  Una corrección de categoría reconstruyó las agrupaciones conservando
  los identificadores existentes. Un avance sin cambios mantuvo las
  filas auxiliares y los reintentos conservaron recibos y entidades.
- Un fallo SQL al limpiar la cola tras escribir agregados y metadatos
  revirtió toda la transacción. Expirar el fencing antes de confirmar
  también revirtió el DW. Un COMMIT confirmado en PostgreSQL con acuse
  perdido dejó DynamoDB en la generación previa hasta recuperar el
  recibo original. Un lector externo observó la generación previa
  mientras la transacción estaba abierta.
- El rol ETL ejecutó la interfaz `SECURITY DEFINER` con `search_path`
  fijo en `pg_catalog, pg_temp`. El rol API conservó el endpoint
  existente. Su acceso directo a hechos, tablas auxiliares y refresco
  fue denegado. ETL tampoco tiene acceso directo a tablas auxiliares ni
  permiso para borrar hechos. Productos coincidió con el JSONB de 015
  para un mes completo, un período parcial y filtros de ciudad y tienda.
- La 016 instaló 24 triggers por sentencia. Hay INSERT, UPDATE, DELETE
  y TRUNCATE en seis relaciones. Los cambios de facturas y líneas
  encolan meses, usando valores anteriores y nuevos para UPDATE. Los
  cambios efectivos de fecha, tienda, producto o estados aprobados, un
  TRUNCATE o una referencia de mes irresoluble fuerzan reconstrucción
  completa. Se probó el registro y rollback de un DELETE autorizado. Gold
  conserva la validación que rechaza una instantánea con llaves retiradas.
  La reversión de 016 restauró la respuesta convencional de Productos.

### Costo dirigido

Cuatro publicaciones por modalidad, con 12.000 facturas, 12.000 líneas y
12.000 pagos distribuidos en 12 meses. Cada publicación corrigió 100
facturas históricas, sus líneas y pagos, y comparó la instantánea completa.
La medición incluye la transacción diferencial y su finalización local.

| Modalidad | Publicaciones en segundos | Mediana |
|---|---|---:|
| 015, sin disparadores | 0,754557 / 0,715733 / 0,739656 / 0,734054 | 0,736855 s |
| 016, refresco deshabilitado | 0,766180 / 0,738244 / 0,764401 / 0,763451 | 0,763926 s |
| 016, refresco habilitado | 0,806509 / 0,782365 / 0,790838 / 0,730202 | 0,786601 s |

Las medianas muestran +3,7 % para el registro de cambios y +6,8 % para
la integración completa frente a 015. Ambas modalidades 016 asignaron
90.112 bytes (0,086 MiB), incluidos 49.152 bytes de índices directos.

| Tabla auxiliar | Tabla con TOAST y mapas | Índices directos | Total |
|---|---:|---:|---:|
| `current` | 8.192 B | 16.384 B | 24.576 B |
| `dirty` | 16.384 B | 16.384 B | 32.768 B |
| `monthly` | 16.384 B | 16.384 B | 32.768 B |

La comparación entre 015 y 016 deshabilitada mide la instrumentación de
triggers en esta muestra. La diferencia quedó dentro de la variación
entre ejecuciones. Con 016 habilitada se suma la verificación del
predecesor y el refresco del mes. La muestra representa el patrón
diferencial. La escala de Juan fue de 730.000 facturas y 2.665.000
líneas, con G1 de 9,063 MiB y 16,008 MiB tras los ensayos de G2 y rollback.
La verificación en la escala oficial y la latencia HTTP siguen pendientes.

### Comprobaciones

- Suite dirigida final de Gold y control de publicación, 41 aprobadas
  y 5 omitidas. Se omitieron las tres mediciones ya ejecutadas y dos
  casos que requieren PySpark.
- Suite completa con medición habilitada, 735 aprobadas, 19 omitidas por
  falta de PySpark, 10 fallidas y 82 errores. Los fallos y errores se
  concentran en los fixtures locales de Terraform de
  `test_bronze_incremental_iam.py` y `test_emrfs_diagnostic.py`.
  Los fixtures de IAM referencian `local.gold_release_jobs` sin definirlo
  en su configuración sintética. La intervención no modifica esos fixtures.
- Los dos casos corregidos aprobaron en ejecución individual. Pasaron
  `ruff check .`, `ruff format --check .` y `git diff --check`.

Para repetir la prueba, crear un clúster separado sin TCP con roles
`ceiba_api` y `ceiba_etl`. Configurar `CEIBA_TEST_POSTGRES_DSN` con
su socket Unix y ejecutar `uv run pytest tests/integration/test_gold_monthly.py`.
Agregar `CEIBA_TEST_MONTHLY_BENCHMARK=1` para repetir la medición.

Los dos casos preexistentes de `test_gold_glue_job.py` apuntaban a un
símbolo que el entry point ya no importa. Ahora comprueban que el rechazo
de `verify_invocation` precede a la conexión y que una aprobación
válida vincula la versión del secreto, los controles y la ruta sin backfill.

### Diagnóstico final del 8 de diciembre

| Resultado original | Fixture o dependencia | Causa |
|---|---|---|
| 81 errores de Bronze y 1 de EMRFS | `policy` y su alias `bronze_policy` | El HCL sintético copiaba `locals.tf` sin definir `local.gold_release_jobs`. Terraform Console emitía una advertencia antes del JSON y Python terminaba con `JSONDecodeError`. |
| 3 fallos de configuración Glue | `glue_config()` | Faltaba la misma dependencia en los dos casos de configuración deshabilitada y el de argumentos protegidos. |
| 7 fallos de validación Glue | `glue_config()` y plan local | El plan emitía `Reference to undeclared local value` antes de evaluar las prohibiciones esperadas. |

Cinco casos representativos reprodujeron el diagnóstico en copias aisladas
de `2aab01d` (antes de D23.5.1) y `323fb8d`. La dependencia del fixture
es preexistente y se remonta a la incorporación de `local.gold_release_jobs`
en `a103964`. Tras definir el mapa vacío en los dos fixtures, pasaron 91
casos. El caso de argumentos protegidos pasó en `2aab01d` y falló en
`323fb8d` porque D23.5.1 añadió `september_approval_sha256=None` al
resultado del parser para los lotes anteriores. Se corrigió la aserción
exacta y se comprobó que Bronze rechaza un hash de septiembre en lote 01.
Esa regresión era de prueba. No se identificaron regresiones de
D23.5.1.1 en los 92 resultados.

Resultado final dirigido, **92 aprobadas**. Terraform 1.17.2 con el
proveedor AWS 6.74.0 del espejo local aprobó **15 planes simulados**
de `silver-gold.tftest.hcl` y `gold-transition.tftest.hcl`. El sandbox
bloqueó inicialmente el socket Unix del proveedor. La ejecución autorizada
en la copia de `/tmp` confirmó la causa ambiental. El proveedor conserva
un aviso de deprecación de `expected_bucket_owner` en el logging EMRFS.
Ruff, formato y `git diff --check` pasaron.

Las verificaciones locales relevantes para Step Functions cubrieron los
argumentos protegidos, el alcance IAM y los controles de publicación.
La aprobación de septiembre sigue siendo obligatoria para el lote 03 y
Terraform conserva su rechazo del inventario 03 en el flujo vigente.
No quedó un bloqueo local de esta verificación. D23.5.2 sigue pendiente.

## Secuencia futura, pendiente de aprobación

1. Coordinar con Juan y Josue la ventana y el release. Tras verificar la
   identidad, el recibo y CURRENT de G1 en PostgreSQL, S3 y DynamoDB,
   resolver cualquier finalización pendiente. Suspender publicaciones y
   escrituras concurrentes. Confirmar roles, propietario, versión y
   definiciones instaladas.
2. Verificar el espacio y presupuesto vigentes de Neon. Medir tamaño del
   proyecto y del DW, margen para tablas, índices, TOAST, versiones muertas,
   WAL y espacio temporal pico durante inicialización, reconstrucción y
   rollback. Mantener el límite auxiliar de 100 MiB y suficiente margen
   para crecimiento y mantenimiento. Juan observó 781.693.244 bytes de
   escrituras temporales acumuladas al inicializar. Medir el pico
   simultáneo y la concurrencia de CPU, memoria, conexiones y bloqueos.
3. Aplicar 015 después de 014 y validar Productos/Pagos. Aplicar 016
   como propietario. Con la cola limpia, ejecutar en READ COMMITTED
   `SELECT dw_product_monthly.refresh_generation(1::bigint, :huella_gold_1)`
   como ETL dentro de una transacción con el bloqueo Gold y la huella
   verificada. Conciliar hechos, permisos, filtros y los 24 triggers.
   Confirmar y repetir la consulta para validar `already_current`.
4. Configurar `CUSTOMER_CEIBA_GOLD_MONTHLY_AGGREGATES=016` en el driver
   Gold del release autorizado. Confirmar la configuración, los permisos,
   la latencia HTTP oficial y los márgenes operativos antes de reanudar
   publicación. Si se revierte 016, detener Gold, desactivar el switch y
   ejecutar el rollback SQL bajo el bloqueo de publicación. Volver a
   conciliar la ruta 015 antes de reanudar.

D23.4.3 sigue abierta hasta la activación y medición HTTP oficial. Quedan
pendientes la revisión de capacidad, la coordinación del release y las
aprobaciones de despliegue. D23.5.2 queda pendiente de una intervención
posterior. El lote 03 original sigue reservado para la sustentación.

La rama `feat/d23-final-integration` conserva HEAD `323fb8d`. Los
cambios están en el árbol de trabajo local. El archivo operativo
`infrastructure/silver-release.auto.tfvars.json` sigue sin versionar.
Las operaciones de datos y de publicación se limitaron al laboratorio.
Los únicos accesos externos fueron descargas de paquetes Ubuntu para
ejecutar PostgreSQL en `/tmp`.
