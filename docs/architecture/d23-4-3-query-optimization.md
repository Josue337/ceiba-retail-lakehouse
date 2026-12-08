# D23.4.3 · Optimización de Productos y Pagos

## Cambios propuestos

La migración 015 reemplaza transaccionalmente las dos funciones. Conserva
firmas, propietarios, ACL, `STABLE`, `SECURITY DEFINER`, `search_path` fijo
y validaciones de estado de venta, publicación y rango. Se aplica después
de 014. Los importes y cantidades se mantienen en `numeric`.

- Productos trabaja con identificadores de producto, categoría y marca
  en el conjunto de líneas. Calcula importes y cantidades por producto y
  deduplica las membresías de categoría y marca dentro de cada factura.
  Una agrupación sobre esas membresías obtiene los conteos de los dos
  niveles. Los grupos de categoría y marca corresponden a pares de código
  y etiqueta, incluidos los valores nulos.
- Pagos agrupa a nivel de factura y medio antes de calcular estadísticas
  por medio y mes. Un medio repetido aporta todos sus registros e importes,
  una sola factura a ese medio y una sola ocurrencia al conteo de medios
  de esa factura. La reconciliación parte de todas las facturas aprobadas,
  obtiene los conteos de facturas pagadas y mixtas, y detecta faltantes y
  diferencias con el total de cabecera.
- El refresco manual invalida las consultas del dashboard, actualiza en
  secuencia las activas y comprueba la publicación. Reutiliza peticiones en
  curso y omite las que se completan antes de su turno. Los informes
  fuera de pantalla se actualizan al abrirlos. El límite de un nuevo
  refetch a la vez corresponde al refresco manual de cada sesión del
  navegador.

La migración preserva las expresiones de orden del contrato. Si un mismo
código y distintos nombres empatan también en ventas, el original carece
de un desempate explícito. Gold valida la unicidad por código en las
dimensiones de categoría y marca.

## Reproducción en PostgreSQL 17

La sesión persistente de Codex conservaba sus grupos anteriores. Un proceso
WSL nuevo de `juanc` heredó el grupo `docker` y permitió trabajar en el
contenedor con los límites originales. La instancia auxiliar PostgreSQL 18
se detuvo después de recuperar este acceso.

Desde la raíz del repositorio, en el entorno con acceso a Docker, exportar
primero las definiciones instaladas. El hash identifica si `dw` corresponde
al estado anterior, a V3 u otro candidato. Conservar la exportación como
referencia para una reversión local o revisión.

```bash
mkdir -p /tmp/ceiba-d2343
docker exec -i ceiba-dw-perf psql -XAt -v ON_ERROR_STOP=1 \
  -U ceiba_admin -d ceiba_dw_benchmark > /tmp/ceiba-d2343/installed-before-015.sql <<'SQL'
SELECT pg_get_functiondef(p.oid) || ';'
FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
WHERE n.nspname = 'dw'
  AND p.proname IN ('product_analytics', 'payment_analytics')
ORDER BY p.proname;
SQL

docker exec -i ceiba-dw-perf psql -X -v ON_ERROR_STOP=1 \
  -U ceiba_admin -d ceiba_dw_benchmark \
  < sql/migrations/015_optimize_product_payment_analytics.sql

docker exec -i ceiba-dw-perf psql -X -v ON_ERROR_STOP=1 \
  -U ceiba_admin -d ceiba_dw_benchmark \
  < scripts/benchmarks/query_optimization/regression.sql

set -o pipefail
bash scripts/benchmarks/query_optimization/run_benchmark.sh 3 \
  | tee /tmp/ceiba-d2343/pg17-comparison.txt
```

En el contenedor existente, la definición instalada de Productos coincidía
con V3 y el cuerpo de Pagos coincidía con el original. Ambas funciones
pertenecían a `ceiba_admin`, eran `STABLE SECURITY DEFINER`, fijaban
`search_path` a `pg_catalog, pg_temp` y concedían ejecución a `ceiba_api`.
Las muestras de referencia proceden de `benchmark_reference`, que
conserva los cuerpos originales. La evidencia identifica cada definición
y el respaldo de la instalación previa por sus hashes.

El benchmark identifica funciones por hash, registra configuración y
compara referencias y candidatas sobre el mismo conjunto. Alterna el
orden entre rondas y ejecuta la pareja Productos y Pagos en sesiones
independientes para la medición concurrente. Cada consulta usa
`SET ROLE ceiba_api`. `EXPLAIN ANALYZE` evalúa el JSON completo y evita
transferirlo al cliente. `Execution Time` mide el servidor. Para evaluar
el presupuesto concurrente, tomar el máximo de los dos tiempos de cada
pareja. Registrar también la duración HTTP completa antes de un despliegue.

Para recrear el volumen en una base desechable llamada
`ceiba_dw_benchmark`, provisionar localmente los roles `ceiba_api` y
`ceiba_etl` y aplicar 001 a 014. Ejecutar en orden
`load_dimensions.sql`, `load_facts.sql`, `enrich_synthetic_data.sql`,
`register_publication.sql` y `preserve_original_functions.sql` desde
`scripts/benchmarks/query_optimization/`. Los dos cargadores reciben
`-v target_schema=dw` y el de hechos recibe además `-v optimized=false`
para el esquema estándar. Registrar por separado cualquier ensayo con
`sql/bootstrap/optimized_storage.sql` y `-v optimized=true`.
Preservar las referencias inmediatamente después de 014 en la copia
nueva. Los scripts de datos son para una base de benchmark vacía.

Para un PostgreSQL aislado por socket Unix se puede ejecutar
`uv run python scripts/benchmarks/query_optimization/run_local.py SOCKET --port PUERTO --runs 3`
desde la raíz del repositorio. La opción `--regression` ejecuta la comprobación
SQL. Las opciones `--work-mem` y `--jit` solo cambian sesiones del benchmark.

La regresión SQL inserta casos sintéticos en una transacción que revierte
al terminar. Compara JSONB completo, incluido el orden de los arrays, para
todo el período, fechas individuales y combinadas, ciudad, tienda, filtros
combinados y resultados vacíos. Verifica medibles concretos para líneas
repetidas, unidades decimales, atributos nulos, facturas con el mismo
número en distintas claves de negocio, pagos mixtos, medios repetidos,
anulaciones, faltantes y descuadres. También verifica el error de rango,
la ejecución como `ceiba_api`, el rechazo de lectura directa de clientes
y escritura de pagos, y la ausencia de permiso `EXECUTE` para `PUBLIC`.

### Resultado de la migración 015

PostgreSQL 17.12 ejecutó tres rondas alternadas en el contenedor de 2 CPU,
2 GiB y red deshabilitada. El conjunto contenía 730.000 facturas,
2.665.000 líneas y 760.000 pagos. La configuración fue `work_mem = 4MB`,
JIT activo y hasta dos workers por consulta. La regresión SQL pasó en
los ocho escenarios, incluidos los controles comerciales, financieros
y de seguridad.

Tiempos de servidor en segundos. Cada celda indica mediana y máximo.

| Endpoint | Original individual | 015 individual | Original concurrente | 015 concurrente |
|---|---:|---:|---:|---:|
| Productos | 46,856 / 47,062 | 11,702 / 12,577 | 47,556 / 50,584 | 11,733 / 13,607 |
| Pagos | 8,848 / 9,159 | 4,912 / 4,960 | 9,826 / 11,480 | 4,888 / 5,859 |

Productos incumplió ambos objetivos en las tres rondas. Pagos quedó
por debajo de 5 s individual y de 8 s concurrente en sus tres muestras
por modalidad. El tiempo de completar la pareja lo determinó Productos.
En la primera ronda de 015, Productos leyó 67.385 bloques temporales y
escribió 67.464. El original leyó 338.671 y escribió 215.015. El plan
interno de 015 registró ordenaciones externas de 56.848 kB por factura
y 77.496 kB por producto. La consulta todavía agrupa y cuenta facturas
distintas sobre las líneas cada vez que recibe una petición.
[Muestras de PostgreSQL 17](../evidence/d23-4-3-query-optimization.json).

## Prototipo local de agregados diarios

El generador prepara un esquema de benchmark con una vista materializada
por fecha y tienda. Cuenta facturas distintas en cuatro granularidades
(producto, categoría, marca y total por fecha y tienda). Cada factura
pertenece a una sola fecha y tienda, por lo que esos conteos se pueden sumar
entre particiones para cada granularidad. Los importes y cantidades por
producto conservan `numeric`. Pagos ejecuta la misma definición de 015
en la comparación concurrente.

```bash
uv run python scripts/benchmarks/query_optimization/build_product_rollup.py /tmp/ceiba-d2343
docker exec -i ceiba-dw-perf psql -X -v ON_ERROR_STOP=1 \
  -U ceiba_admin -d ceiba_dw_benchmark < /tmp/ceiba-d2343/rollup.sql
docker exec -i ceiba-dw-perf psql -X -v ON_ERROR_STOP=1 \
  -U ceiba_admin -d ceiba_dw_benchmark < /tmp/ceiba-d2343/rollup-regression.sql
bash scripts/benchmarks/query_optimization/run_benchmark.sh 3 dw benchmark_product_rollup
```

La prueba carga los casos sintéticos dentro de una transacción, refresca la
vista en esa misma transacción y revierte ambas operaciones. La preparación
requiere que el esquema `benchmark_product_rollup` aún no exista. Antes
de incorporar el prototipo a Gold, se requiere acordar la vigencia de los
agregados, las reconstrucciones por cambios de dimensiones y estado, y la
publicación atómica con su generación. La vista de ensayo es una instantánea
que se refresca explícitamente.

En PostgreSQL 17.12, la creación de la vista, el índice y las funciones
tardó 40,362 s. La vista quedó con 7.448.750 filas y ocupó 547.807.232
bytes con su índice. La dispersión de SKU, marcas y categorías entre
fechas y tiendas aumenta el cardinal intermedio. La regresión reprodujo
los ocho escenarios de JSONB y verificó que `ceiba_api` no pudiera leer
la vista directamente.

Tiempos de servidor en segundos en las tres rondas alternadas, para
peticiones sin filtros. Cada celda indica mediana y máximo.

| Medición | 015 en la misma tanda | Prototipo |
|---|---:|---:|
| Productos individual | 11,103 / 11,152 | 2,156 / 2,216 |
| Productos concurrente | 11,490 / 11,719 | 3,127 / 3,188 |
| Pagos individual | 4,223 / 4,285 | 4,241 / 4,446 |
| Pagos concurrente | 4,691 / 5,141 | 6,162 / 6,199 |
| Pareja concurrente | 11,490 / 11,719 | 6,162 / 6,199 |

Productos cumplió los dos umbrales en las tres rondas del prototipo.
La pareja también cumplió el umbral de 8 s. Las seis consultas de
Productos sobre la vista registraron cero lecturas y escrituras
temporales. El prototipo demuestra que los objetivos son alcanzables
con los límites originales si los conteos exactos se calculan durante
la preparación de los datos.
[Muestras y plan de la 015](../evidence/d23-4-3-query-optimization.json).

## Experimentos previos en PostgreSQL 17

Tiempos aportados al retomar la tarea, en segundos.

| Consulta / candidato | Individual | Observación |
|---|---:|---|
| Productos original | 44,301 | Repite agregaciones distintas sobre líneas con atributos de texto. |
| Productos V1 | 11,819 | Identificadores compactos y agregación previa por producto. |
| Productos V1.1 | 10,990 | Promedio con JIT. Equivalencia completa sin filtros. |
| Productos V1.1, JIT desactivado | 10,373 | Promedio con ajuste de sesión. |
| Productos V2 | 17,735 | `GROUPING SETS` aumentó el costo total. |
| Productos V3 | 11,518 | Separar importes y conteos quedó por detrás de V1.1. |
| Productos con merge forzado | 12,162 | Recorrió el índice de líneas por factura, pero volvió a ordenar millones de filas para las agrupaciones. |
| Pagos original | 8,484 | Materialización de pagos y varias ordenaciones distintas. |

Los planes de ejecución de `/tmp/ceiba-d2343/` muestran ordenaciones
externas y reprocesamiento de temporales. El plan de Productos V1 todavía
registra 113.716 bloques temporales leídos y 84.359 escritos. En Pagos
original hay 55.860 bloques leídos y 44.352 escritos. El volumen disperso
de facturas explica por qué una mejora en los pocos grupos de salida
todavía deja trabajo considerable en las agrupaciones intermedias.

## Ensayo complementario en PostgreSQL 18.6

Durante el primer ensayo, el socket de Docker rechazó el acceso y
`sudo` exigió autenticación interactiva. Se creó una instancia
PostgreSQL 18.6 separada, con socket Unix, esquema estándar,
4.290.642 registros sintéticos y `work_mem = 4MB` en las rondas base.
El entorno complementario no tiene los límites Docker de 2 CPU y 2 GB.

Las pruebas exploratorias que siguen miden una ejecución individual por
configuración. V4, V5, V6, P2 y P3 produjeron JSONB idéntico al de V1.1 o P1
sin filtros en este conjunto. La regresión de la migración compara
directamente con los originales y añade los escenarios filtrados.

| Variante | 4 MB, JIT activo | Resultado |
|---|---:|---|
| Productos V1.1 | 9,388 s | Referencia exploratoria con conjuntos de líneas compactos. |
| Productos V4 | 12,066 s | Deduplicar pares de categoría o marca y factura en subconsultas aumentó el tiempo. |
| Productos V5 | 8,946 s | Agregar categorías y marcas por factura redujo lecturas temporales a 92.016 bloques. |
| Productos V6 | 8,825 s | Una pasada sobre las membresías redujo las lecturas a 83.616 bloques. Seleccionado para 015. |
| Pagos P1 | 4,579 s | Agrupar antes por factura y medio redujo ordenaciones sobre pagos crudos. |
| Pagos P2 | 4,298 s | El acceso directo a facturas, fechas y tiendas evitó los joins a hora y canal. |
| Pagos P3 | 4,092 s | Compartir los conteos de facturas pagadas y mixtas con conciliación redujo lecturas a 36.686 bloques. Seleccionado para 015. |

Con 32 MB por sesión y JIT desactivado, Productos V6 duró 8,181 s y Pagos
P3 duró 4,499 s. El ensayo de 16 MB tampoco alcanzó 5 s para Productos.
Con 128 MB por sesión y JIT desactivado, Productos pasó de 83.616 a
36.690 bloques temporales leídos, pero duró 8,658 s individual y 9,420 s
en pareja. En esa pareja Pagos tardó 5,095 s. Se descartó ese ajuste.
La migración conserva la configuración de memoria y JIT del servidor.

### Comparación final

Tiempos de servidor en segundos sobre tres rondas por variante.
Cada celda muestra mediana y máximo. Las rondas de 015 se hicieron después
de las de referencia, en la misma instancia y con la misma configuración.

| Endpoint | Original individual | 015 individual | Original concurrente | 015 concurrente |
|---|---:|---:|---:|---:|
| Productos | 26,223 / 28,038 | 8,946 / 9,044 | 27,426 / 30,851 | 9,361 / 9,421 |
| Pagos | 6,946 / 8,289 | 4,092 / 4,160 | 7,898 / 8,533 | 4,730 / 4,753 |

Productos excedió 5 s individual y 8 s en pareja. Pagos quedó debajo de
ambos umbrales para su propia consulta en las tres rondas, aunque el
tiempo de completar ambos endpoints supera 8 s por Productos. Las
mediciones de aceptación corresponden a PostgreSQL 17.

El plan interno de Productos conserva dos ordenaciones externas de
67.136 y 108.504 kB correspondientes a la agrupación por factura y por
producto. En Pagos, las agregaciones por factura y medio y por factura
derramaron 62.544 y 27.696 kB respectivamente. Los tiempos con
instrumentación interna se registraron aparte de las rondas comparativas.
[Muestras y conteos](../evidence/d23-4-3-query-optimization.json).

### Validaciones

- PostgreSQL aprobó la regresión SQL completa, incluidos JSONB, importes,
  reconciliación, errores de rango y privilegios efectivos.
- Pasaron Ruff, ESLint, TypeScript y la regresión de refresco con
  React Query. Esa prueba comprueba solicitudes activas, invalidación
  diferida y reutilización de peticiones en curso.
- Las suites de API analítica y Productos aprobaron sus 33 casos.
- La suite Python registró 668 aprobadas, 141 omitidas y dos fallos en
  `test_gold_glue_job.py` por ausencia de `verify_approval`. Los mismos
  fallos se reprodujeron en una exportación del commit base autorizado.

## Integración para revisión de Josué

Revisar la migración y el cambio de refresco juntos. La aceptación de
la 015 sigue abierta porque Productos superó ambos umbrales. El
prototipo se conserva en `benchmark_product_rollup` y el contenedor
sirve la 015 desde `dw`. Antes de una activación, acordar la validación HTTP de
extremo a extremo y la reversión. Para revertir el cambio local, reponer
ambas definiciones previas en una transacción como propietario de las
funciones y verificar los hashes y permisos.

La publicación incremental de agregados debe reconstruir las particiones
afectadas por cambios de estado, importes y dimensiones y activar la
versión junto con Gold. El prototipo requiere acordar ese contrato y
medir el coste de actualización, almacenamiento y recuperación antes
de integrarlo. La vista del benchmark ocupó unos 522 MiB adicionales.
La revisión de capacidad debe considerar también el espacio transitorio
de una reconstrucción.

## Revisión de capacidad y estabilidad para Josué

El límite de trabajo es 100 MiB adicionales en total por candidato,
incluidos sus índices y estructuras auxiliares. El DW oficial ocupaba
668.590.080 bytes según la medición comunicada por Josué. El presupuesto
se evalúa contra el límite de 1 GB por proyecto que comunicó para Neon.
El agregado diario por tienda del ensayo original queda descartado
para integración por capacidad. Se conserva su evidencia y su esquema
de benchmark para reproducir la comparación.
[Inventario, muestras y evidencias de la revisión](../evidence/d23-4-3-capacity-review.json).

### Inventario del prototipo original

| Componente | Bytes | MiB |
|---|---:|---:|
| Heap de `benchmark_product_rollup.daily` | 492.830.720 | 470,000 |
| FSM | 139.264 | 0,133 |
| VM | 16.384 | 0,016 |
| TOAST, incluido su índice vacío | 8.192 | 0,008 |
| Subtotal de tabla, `pg_table_size` | 492.994.560 | 470,156 |
| B-tree `daily_grain_fecha_id_tienda_id_idx` | 54.927.360 | 52,383 |
| **Total, `pg_total_relation_size`** | **547.921.920** | **522,539** |

La vista contiene 7.448.750 filas y ocupa en promedio 66,16 bytes de heap
y 73,56 bytes totales por fila. El TOAST contiene cero filas y su índice
vacío ocupa una página. El B-tree cubre las 7.448.750 filas vivas; el
catálogo estimó 7.447.515 entradas y registró 46 escaneos. Es el único
índice directo de la vista y no hay índices duplicados. Los híbridos
eliminan ese índice al reducir las filas servidas por los agregados.

| Grano por fecha y tienda | Filas | Bytes promedio por tupla |
|---|---:|---:|
| Producto | 2.638.350 | 72 |
| Categoría | 2.183.213 | 56 |
| Marca | 2.582.043 | 56 |
| Total de facturas | 45.144 | 56 |

La fecha y la tienda se repiten en los cuatro granos y los importes
y cantidades solo se almacenan en el grano producto. Los otros tres
conteos requieren deduplicación propia. Una factura con varios productos
de una categoría ilustra por qué sumar los conteos por producto
sobrecontaría en categoría, marca y total. Colapsar tiendas y períodos
reduce la repetición para las consultas que cubren particiones completas.

### Repetición independiente de 015

Tres rondas en PostgreSQL 17.12, con 2 CPU, 2 GiB, el mismo conjunto
sintético y las funciones `dw` de 015. Los agregados compactos se
construyeron después. El runner registró los hashes de las funciones.
Los tiempos de servidor en segundos se muestran como mediana y máximo.

| Endpoint | Original individual | 015 individual | Original concurrente | 015 concurrente |
|---|---:|---:|---:|---:|
| Productos | 49,624 / 51,735 | 11,546 / 11,555 | 49,282 / 49,774 | 11,455 / 11,538 |
| Pagos | 9,531 / 11,324 | 4,468 / 4,555 | 11,532 / 12,718 | 4,884 / 4,942 |

015 mejora ambos endpoints y Pagos queda dentro del presupuesto.
Productos mantiene abiertos los objetivos de 5 s individual y 8 s
concurrente. El registro local conserva un bloque final duplicado
de salida por una edición del runner durante su ejecución. El análisis
usa las 24 mediciones completas de las tres rondas.

### Reproducción de los candidatos compactos

Los candidatos se construyen desde las mismas tablas de hechos. Guardan
identificadores de dimensión y conteos enteros exactos. Los importes y
cantidades siguen en `numeric`. Los nombres y etiquetas se obtienen de
las dimensiones existentes. Cada candidato usa una vista materializada
sin índices propios y verifica el tamaño total antes del commit.

- **Global** usa cuatro grupos de agregados para solicitudes sin filtros.
  Las solicitudes con cualquier filtro se ejecutan mediante la consulta
  exacta de 015.
- **Por fecha** agrupa por día en todas las tiendas. Suma conteos exactos
  de facturas de fechas disjuntas. Delega los filtros por ciudad y tienda
  a 015.
- **Por fecha con enteros** prueba la misma granularidad con identificador
  de producto y conteo diario en `integer`. PostgreSQL rechaza cualquier
  conversión que exceda el rango del tipo. Los conteos de salida se
  recomponen en `bigint` y los importes y cantidades conservan `numeric`.
- **Por mes** agrega meses completos en todas las tiendas. Admite límites
  de mes y límites abiertos. Delega fechas parciales, ciudades y tiendas
  a 015.

```bash
uv run python scripts/benchmarks/query_optimization/build_product_rollup.py /tmp/ceiba-d2343
uv run python scripts/benchmarks/query_optimization/build_compact_rollups.py /tmp/ceiba-d2343

db() {
  docker exec -i ceiba-dw-perf psql -X -v ON_ERROR_STOP=1 \
    -U ceiba_admin -d ceiba_dw_benchmark "$@"
}
db < scripts/benchmarks/query_optimization/audit_product_rollup.sql
db < scripts/benchmarks/query_optimization/audit_compact_growth.sql
db < /tmp/ceiba-d2343/compact-global.sql
db < /tmp/ceiba-d2343/compact-global-regression.sql
db < /tmp/ceiba-d2343/compact-month.sql
db < /tmp/ceiba-d2343/compact-month-regression.sql
db < scripts/benchmarks/query_optimization/audit_product_rollup.sql
bash scripts/benchmarks/query_optimization/run_benchmark.sh 3 \
  benchmark_product_global benchmark_product_month
BENCHMARK_START_DATE=2025-04-01 BENCHMARK_END_DATE=2026-05-31 \
  bash scripts/benchmarks/query_optimization/run_benchmark.sh 3 \
  benchmark_product_global benchmark_product_month
BENCHMARK_CITY="Synthetic city 1" \
  bash scripts/benchmarks/query_optimization/run_benchmark.sh 3 \
  benchmark_product_global benchmark_product_month
```

`pg_total_relation_size` es el total imputado a cada vista. Incluye
`pg_table_size` y `pg_indexes_size`. El detalle de TOAST, FSM, VM y los
índices explica ese total. Los conteos del heap son exactos y
`reltuples` aporta la estimación de entradas lógicas del índice.
El delta de `pg_stat_database.temp_bytes` y `temp_files` mide la escritura
temporal acumulada durante cada construcción aislada. El pico simultáneo
de disco requiere instrumentación adicional. La consulta de crecimiento
estima filas y bytes por período de los candidatos que quedaron instalados.

| Candidato | Filas | Bytes durables | MiB durables | Bytes temporales escritos al construir |
|---|---:|---:|---:|---:|
| Global | 3.983 | 278.528 | 0,266 | 484.474.880 |
| Meses completos | 79.660 | 4.759.552 | 4,539 | 450.888.688 |
| Día sin tienda, con y sin reordenación física | 1.848.916 | 109.068.288 | 104,016 | 449.037.296 en la reordenación |
| Día sin tienda con identificador y conteo en `integer` | 1.848.916 | 106.446.848 | 101,516 | 449.032.508 |

La variante diaria de columnas anchas rebasó el límite y PostgreSQL
revirtió la construcción antes del commit. El cambio de orden y el tipo
`smallint` para los códigos de grano conservaron el mismo total de bytes.
La variante con dos columnas en `integer` redujo el total en 2.621.440
bytes y seguía 1.589.248 bytes por encima del presupuesto. El control de
capacidad descartó las variantes diarias antes del benchmark de latencia.
El tamaño mensual incluye el espacio auxiliar observado en la auditoría,
posterior a la medición inmediata de la construcción de 4.734.976 bytes.

El candidato mensual ocupó 4,539 MiB para 20 meses. A densidad constante
son unos 0,227 MiB por mes nuevo y 2,72 MiB por doce meses. La proyección
mantiene fijas las cardinalidades de SKU, categoría y marca de la muestra.
El candidato global crece con esas cardinalidades y, a cardinalidad fija,
incorpora más facturas en los mismos 3.983 grupos. Las cifras excluyen
un lote 03 y cualquier experimento en Neon.

Sin filtros, los dos candidatos cumplieron los objetivos en las tres
rondas. Los tiempos de servidor en segundos son mediana y máximo.
El tiempo de la pareja incluye Pagos con la misma definición de 015.

| Candidato | Productos individual | Productos concurrente | Pareja completa |
|---|---:|---:|---:|
| Global | 0,090 / 0,092 | 0,084 / 0,089 | 4,322 / 4,492 |
| Meses completos | 0,122 / 0,122 | 0,118 / 0,123 | 4,340 / 4,482 |

Con filtros explícitos, las tres rondas produjeron estas medianas y
máximos en segundos:

| Filtro y candidato | Productos individual | Productos concurrente | Pareja completa |
|---|---:|---:|---:|
| 2025-04-01 a 2026-05-31, global con 015 | 6,848 / 7,194 | 7,305 / 7,389 | 7,305 / 7,389 |
| 2025-04-01 a 2026-05-31, mensual | 0,113 / 0,126 | 0,123 / 0,129 | 3,279 / 3,382 |
| Ciudad sintética 1, global con 015 | 0,344 / 0,360 | 0,474 / 0,521 | 0,474 / 0,521 |
| Ciudad sintética 1, mensual con 015 | 0,335 / 0,371 | 0,439 / 0,449 | 0,439 / 0,449 |

El mensual es el candidato de menor coste que acelera los meses
completos. El filtro geográfico probado es selectivo y ambas variantes
lo delegaron a los hechos. Los objetivos para rangos que dejan meses
parciales dependen del rendimiento de esa consulta de respaldo.

Las dos regresiones pasaron diez escenarios, con JSONB completo y orden
de arrays. Compararon total, producto, categoría y marca con la consulta
original, además de las conciliaciones y permisos. Los escenarios
incluyen fechas abiertas, meses completos, un rango amplio de meses
parciales, ciudad, tienda, filtros combinados y resultado vacío.

### Fallos de aprobación reproducidos

Se ejecutaron las mismas dos pruebas en la rama de trabajo y sobre una
exportación mediante `git archive` de
`2aab01da8d5a47a50fe81264df42a9085280240f`. Ambas ejecuciones terminaron
con código 1 y los mismos dos fallos:

- `tests/unit/test_gold_glue_job.py::test_gold_invoker_requires_persisted_approval`
- `tests/unit/test_gold_glue_job.py::test_gold_approval_binds_warehouse_version_and_routes_controls`

En ambas versiones, `monkeypatch.setattr` intenta sustituir
`pipelines.gold.glue_job.verify_approval`. Pytest registró
`AttributeError: module 'pipelines.gold.glue_job' has no attribute 'verify_approval'`
y la variante
`AttributeError: 'module' object at pipelines.gold.glue_job has no attribute 'verify_approval'`.
La reproducción conserva las verificaciones de aprobación y los
pipelines de Gold y Silver.

### Interfaz y publicación futura

La portada prioriza el resumen, habilita las consultas secundarias según
la visibilidad de sus tarjetas y ofrece «Consultar productos». Abrir
Productos carga el informe directamente. El cliente comparte solicitudes
en curso por URL, limita a dos las peticiones analíticas simultáneas y
descarta las consultas en cola que han perdido todos sus consumidores.
El refresco verifica primero la publicación y solo actualiza consultas
habilitadas. Si identifica una generación nueva, espera las lecturas
anteriores antes de revalidar. Los filtros se conservan al navegar y las
fechas vacías indican «todo el historial disponible».

La prueba simulada de Chromium cubre acceso, cookies de sesión, tamaños de
pantalla, filtros, navegación, refresco ante un cambio de publicación
simulado, errores 404 y 403, reintento y cierre de sesión. La prueba de
transporte verifica prioridad, deduplicación por clave y descarte de
peticiones en cola. La regresión de refresco también prueba una lectura
en curso al detectar una generación nueva.

La variante de navegador con PostgreSQL utiliza HTTPS local para Next.js
y un adaptador HTTP de loopback para el handler real. El adaptador
ejecuta las consultas mediante `psql` dentro del contenedor, en una
transacción de solo lectura como `ceiba_api`. La ruta del navegador
intercepta el origen remoto y redirige a loopback. Las credenciales de
prueba son ficticias y la prueba bloquea las solicitudes externas de
Chromium.

```bash
# Terminal 1, en la raíz del repositorio y con acceso local a Docker.
uv run python -m scripts.benchmarks.query_optimization.serve_benchmark_http

# Terminal 2, con Chromium y Playwright disponibles.
cd frontend
npm run build
node tests/dashboard-browser.cjs
CEIBA_BROWSER_LOCAL_UPSTREAM=http://127.0.0.1:8015 node tests/dashboard-browser.cjs
```

El adaptador se usa exclusivamente para pruebas locales. Las mediciones
HTTP y de navegador se conservan por separado de `EXPLAIN ANALYZE`.

El handler local contra 015 respondió HTTP 200 para Productos global
en 10,955 s (818.586 bytes), para Productos del 1 al 31 de enero de
2025 en 0,699 s (807.119 bytes) y para Pagos global en 4,313 s. Un
rango invertido y parámetros duplicados obtuvieron HTTP 400. El estado
de publicación respondió HTTP 200. Estos tiempos incluyen el adaptador
de loopback y el cuerpo de la respuesta.

Chromium pasó el flujo real de acceso, KPI, consulta de Productos bajo
demanda, fechas explícitas, conservación del rango al regresar al
tablero y refresco con las funciones 015 instaladas. El cambio de
generación y el reintento ante errores 404 y 403 se verificaron con el
origen simulado. Pytest volvió a registrar 668 pruebas aprobadas, 141
omitidas y los dos fallos preexistentes documentados arriba.

Una futura integración debe escribir los agregados dentro de la misma
transacción PostgreSQL de publicación diferencial. Debe reconstruir
los meses afectados por altas, correcciones, anulaciones y movimientos
de fecha. Los cambios de categoría o marca exigen recalcular todas las
particiones afectadas y vincular los agregados a la misma generación
y recibo que los hechos. Las barreras de fencing, la idempotencia de
reintentos y la recuperación tras rollback o commit deben validarse
antes de integrar el diseño. El prototipo utiliza reconstrucciones
explícitas y permanece en esquemas exclusivos del benchmark.

La función de servicio debe comprobar que el agregado corresponde a la
generación que puede leer en la misma instantánea. Una generación sin
agregados habilitados puede servirse mediante la consulta exacta de 015.
El plan de capacidad debe presupuestar tablas coexistentes durante la
reconstrucción, escritura temporal y WAL según las reglas de cómputo de
Neon que se acuerden en la revisión. El volumen temporal medido en el
ensayo local supera el tamaño durable, por lo que una reconstrucción
completa en cada publicación merece una prueba y un presupuesto propios.

## Preparación definitiva de la 016

Josué autorizó preparar la integración mensual y probarla localmente. La
integración en Gold y la latencia HTTP oficial se validarán en conjunto
antes de cerrar D23.4.3. La migración incremental crea un esquema de
servicio y conserva el inventario oficial de doce tablas en `dw`.

### Orden de revisión

| Entrega | Archivos | Dependencias |
|---|---|---|
| A. SQL convencional | `sql/migrations/015_optimize_product_payment_analytics.sql` | Migraciones 001 a 014 |
| B. Frontend | `frontend/src/app/{page.tsx,globals.css}`, `frontend/src/components/dashboard/{chart-panel,dashboard-filters}.tsx`, `frontend/src/components/layout/dashboard-refresh.tsx`, `frontend/src/lib/{dashboard-api,dashboard-refresh}.ts` y las pruebas de navegador, refresco y transporte en `frontend/tests/` | Contratos HTTP existentes. Funciona con la 015 antes de instalar la 016 |
| C. Agregado mensual | `sql/migrations/016_product_monthly_aggregates.sql`, `sql/rollback/016_product_monthly_aggregates.sql`, pruebas y utilidades descritas abajo | Requiere 015. La futura llamada del publicador requiere coordinación con Josué |

Para revisar el árbol de trabajo, usar `git diff -- frontend` y revisar
también las pruebas nuevas de frontend. Los SQL nuevos de A y C se
pueden revisar con `git diff --no-index /dev/null RUTA` para cada
migración y su reversión. Los ensayos bajo
`scripts/benchmarks/query_optimization/` y la evidencia por etapa se
revisan aparte de la lógica de producción. Ninguna prueba del frontend
necesita instalar C.

La 016 preserva el OID, propietario y permisos de `dw.product_analytics`
al reemplazar su definición. Guarda el cuerpo instalado de la 015 en el
esquema auxiliar, como respaldo para las consultas y para revertir.
Pagos continúa con la definición de la 015. Durante la instalación la
ruta mensual queda deshabilitada hasta registrar una generación completa.
El instalador debe ser propietario de la función y de las relaciones
requeridas para los disparadores y bloqueos. Los roles de aplicación se
aprovisionan con el procedimiento existente.

### Qué consulta responde

| Solicitud o estado | Ruta |
|---|---|
| Sin filtros, generación completa y vigente | Agregado de todos los meses |
| Inicio en el primer día y fin en el último día de su mes | Agregado de los meses exactos |
| Un solo límite | Agregado si el inicio es primer día o el fin es último día; 015 en los demás casos |
| Mes parcial, rango invertido o límites no finitos | 015 con los mismos argumentos y validaciones |
| Ciudad, tienda o combinación con fechas | 015 con todos los filtros |
| Intervalo vacío compatible | Agregado con totales y arrays vacíos según el contrato |
| Generación obsoleta, fuente distinta, recibo inconsistente, cambios pendientes o filas faltantes | 015 |
| Sin inicializar | 015 hasta completar una publicación válida |

Cada factura pertenece a exactamente un mes mediante
`fact_factura.fecha_id`. La construcción deduplica `factura_id` por mes
y por grano (producto, categoría, marca o total). Los conjuntos de
facturas de meses distintos son disjuntos y por eso sus conteos se pueden
sumar dentro de cada grano. Los conteos de un grano se calculan de forma
independiente de los demás. Los códigos y etiquetas de categoría y marca
se codifican como pares que conservan nulos y mantienen una identidad
estable aunque cambie el orden de las dimensiones. Las cantidades,
ventas y operaciones de redondeo conservan `numeric`. Los encabezados
e importes de Pagos conservan las reglas de 015.

### Interfaz para el publicador Gold

`dw_product_monthly.refresh_generation(p_generation bigint, p_fingerprint text)`
se puede ejecutar como `ceiba_etl` en `READ COMMITTED`. Requiere la generación
y huella de 64 caracteres del CURRENT PostgreSQL, con un recibo cuyo
`execution_id` coincida con `receipt_owner`. Usa el mismo bloqueo asesor
transaccional que Gold, `2026120101`. También bloquea las entradas
comerciales en modo SHARE durante la construcción, que permite lectura
concurrente y excluye DML ajeno. Los disparadores recogen cambios por
sentencia en tablas de transición. El endpoint de lectura carece de
acceso directo al esquema auxiliar, y `ceiba_etl` solo puede ejecutar
la interfaz.

- Inserciones, correcciones o anulaciones de facturas y ventas registran
  los meses resultantes de las filas anteriores y nuevas. Los cambios de
  fecha reconstruyen el origen y el destino. Las eliminaciones autorizadas
  registran la ubicación anterior y reconstruyen incluso meses que quedan
  vacíos. Los privilegios de borrado siguen sujetos a la política de Gold.
- Cambios en producto, tienda, fechas comerciales, estados aprobados,
  un TRUNCATE o una referencia temporal sin resolver fuerzan una
  reconstrucción exacta. Ante una separación entre generaciones también
  se reconstruye el conjunto completo. Ante escrituras dentro de la
  misma generación ya instalada, se deshabilita la ruta y se rechaza
  volver a publicarla bajo esa identidad.
- El resultado contiene `status`, `generation`, `rows` y `months_rebuilt`.
  `rebuilt` cuenta meses resultantes en el conjunto reconstruido.
  `incremental` cuenta meses afectados, incluidos los que quedan vacíos.
  `already_current` devuelve cero meses y conserva la fecha previa.
  Identidades inválidas, punteros ausentes u obsoletos, otra publicación
  en curso, metadatos incompatibles o exceso del presupuesto abortan la
  operación. No se ejecuta un commit propio.
- Los disparadores deben permanecer habilitados durante la publicación.
  Gold debe validar las tablas y sus conteos, renovar el fencing y
  actualizar el recibo y el puntero como hasta ahora. La 016 no sustituye
  esas verificaciones. El agregado se consulta bajo una sola instantánea
  PostgreSQL con el puntero y el registro de cambios.

```mermaid
flowchart LR
    G["Gold: validar predecesor y fencing"] --> F["Actualizar las 12 tablas oficiales"]
    F --> D["Registrar meses afectados"]
    F --> P["Guardar recibo y CURRENT PostgreSQL"]
    D --> A["Reconstruir meses y registrar generación"]
    P --> A
    A --> C["Renovar fencing y confirmar la transacción"]
    C --> R["Continuar publicación del recibo y control existentes"]
    Q["Productos: instantánea de lectura"] --> M{"Filtros exactos y generación completa"}
    M -->|Sí| X["Consultar agregado mensual"]
    M -->|No| Y["Ejecutar consulta 015"]
```

### Inicializar la generación 1

Tras instalar la 016, comprobar que el CURRENT y el recibo corresponden
a la generación 1 que se quiere inicializar. Confirmar que la carga
comercial de esa generación ya fue verificada por Gold y suspender
escrituras fuera del publicador. Ejecutar con `ceiba_etl` la sentencia
dentro de una transacción que adquiera el bloqueo de publicación,
pasando la huella verificada. Si hubo cambios comerciales desde la
instalación, la inicialización de generación 1 se rechaza. Un rollback
conserva la ruta exacta de la 015. Ante resultado desconocido, volver a
consultar CURRENT y ejecutar el mismo llamado si sigue vigente.

```sql
BEGIN;
SELECT dw_product_monthly.refresh_generation(1, :huella_gold_1);
COMMIT;
```

### Publicar la generación 2

El siguiente ejemplo representa la transacción de Gold y usa parámetros
que el orquestador debe vincular. La parte marcada como existente debe
mantener las comprobaciones de carga, predecesor, fencing y recuperación
del publicador. La ruta `RECOVERED` puede verificar la misma generación
sin volver a registrar datos ni duplicar filas.

```sql
BEGIN;
-- Gold adquiere el bloqueo, valida el predecesor y aplica los cambios.
-- Gold registra el recibo y escribe CURRENT en esta misma transacción.
SELECT dw_product_monthly.refresh_generation(2, :huella_gold_2);
-- Gold renueva el fencing y conserva su verificación antes de confirmar.
COMMIT;
```

La llamada se realiza después de la última escritura a hechos, dimensiones
y estado comercial, y antes del commit. Si falla, revertir toda la
transacción de Gold. Si llega un cambio después de la llamada, el registro
de cambios vuelve a impedir la ruta rápida. Si Gold confirma sin invocar
la interfaz, el endpoint puede leer la generación mediante 015. Ante un
commit de resultado desconocido, recuperar primero la identidad del recibo
y CURRENT por el mecanismo existente. Un reintento limpio para la misma
generación es idempotente. Una llamada obsoleta se rechaza.

### Reversión y verificación local

Ejecutar `sql/rollback/016_product_monthly_aggregates.sql` como el mismo
propietario bajo el bloqueo de publicación. El script restaura el cuerpo
de 015 y elimina los disparadores y objetos auxiliares en una transacción.
No revierte datos, recibos o generaciones de Gold. Verificar hashes de
Productos y Pagos frente a los capturados antes de instalar la 016.

Todos los comandos siguientes se ejecutan desde la raíz y contra el
contenedor aislado de 2 CPU y 2 GiB. Las pruebas de publicación confirman
una generación 2 sintética. Realizar los benchmarks SQL de generación 1
antes de ese paso si se quiere conservar la cardinalidad exacta original.
Guardar los registros en un directorio fuera del repositorio.

```bash
d=/tmp/ceiba-d2343-016
mkdir -p "$d"
runner=scripts/benchmarks/query_optimization/run_monthly_016_validation.sh
root=scripts/benchmarks/query_optimization
db() {
  docker exec -i ceiba-dw-perf psql -X -v ON_ERROR_STOP=1 \
    -U ceiba_admin -d ceiba_dw_benchmark "$@"
}
db -Atc "SELECT md5(pg_get_functiondef('dw.product_analytics(date,date,text,text)'::regprocedure)), md5(pg_get_functiondef('dw.payment_analytics(date,date,text,text)'::regprocedure))" > "$d/016-before-hashes.txt"
db < sql/migrations/016_product_monthly_aggregates.sql
db < "$root/initialize_monthly.sql"
db < "$root/monthly_equivalence.sql"
db < "$root/audit_monthly_016.sql"
bash "$runner" benchmark "$d"
bash "$runner" publication "$d"
bash "$runner" http "$d" 016
bash "$runner" rollback "$d"
bash "$runner" http "$d" 015
```

Los archivos de prueba son `initialize_monthly.sql`,
`monthly_equivalence.sql`, `monthly_change_fixture.sql`,
`monthly_policy_cases.sql`, `verify_monthly_publication.py`,
`audit_monthly_016.sql`, `setup_monthly_benchmark.sql`,
`measure_monthly_http.py`, `run_monthly_016_validation.sh`,
`monthly_lifecycle_rehearsal.sql` y `run_monthly_lifecycle.sh` en
`scripts/benchmarks/query_optimization/`. La equivalencia incluye los
dos objetivos independientes, 015 y la consulta original.

### Evidencias de la 016 definitiva

PostgreSQL 17.12 con 2 CPU, 2 GiB y red deshabilitada. La generación 1
sintética tenía 730.000 facturas, 2.665.000 líneas y 760.000 pagos. Las
diez comparaciones devolvieron JSONB completo equivalente a 015 y a la
función original. También se aprobó el respaldo con una fila de agregado
faltante, el acceso de `ceiba_api` al endpoint y la denegación de acceso
directo a las tablas y a la función de actualización. La conciliación
mensual independiente comparó facturas distintas, cantidades e importes
contra los hechos aprobados en ambas generaciones.

| Escenario SQL | Versión | Productos individual | Pagos individual | Productos en pareja | Pagos en pareja | Pareja |
|---|---|---:|---:|---:|---:|---:|
| Sin filtros | 015 | 10,879 / 11,427 | 4,222 / 4,250 | 11,148 / 11,602 | 4,770 / 4,930 | 11,148 / 11,602 |
| Sin filtros | 016 | 0,142 / 0,177 | 4,172 / 4,227 | 0,165 / 0,183 | 4,282 / 4,287 | 4,282 / 4,287 |
| Meses completos | 015 | 6,934 / 7,033 | 3,174 / 3,184 | 7,300 / 7,668 | 3,303 / 3,740 | 7,300 / 7,668 |
| Meses completos | 016 | 0,131 / 0,144 | 3,158 / 3,248 | 0,136 / 0,172 | 3,032 / 3,148 | 3,032 / 3,148 |
| Enero parcial | 015 | 0,369 / 0,389 | 0,290 / 0,297 | 0,453 / 0,505 | 0,444 / 0,515 | 0,453 / 0,515 |
| Enero parcial | 016 con 015 | 0,357 / 0,491 | 0,309 / 0,509 | 0,456 / 0,599 | 0,447 / 0,590 | 0,456 / 0,599 |

Mediana y máximo en segundos de tres rondas. Meses completos comprende
2025-04-01 a 2026-05-31 y enero parcial comprende 2025-01-02 a
2025-01-20. El resultado parcial solo acredita ese subconjunto. Un rango
parcial más amplio y los filtros geográficos todavía dependen de la 015.

El HTTP local ejecutó el handler real con PostgreSQL y consumió el
cuerpo completo. Se usaron las mismas fechas y la misma generación 2
sintética antes y después de revertir la 016. Cada celda indica mediana
y máximo en segundos de tres rondas.

| HTTP local | Versión | Productos individual | Pagos individual | Productos en pareja | Pagos en pareja | Pareja |
|---|---|---:|---:|---:|---:|---:|
| Sin filtros | 015 | 11,085 / 11,325 | 4,409 / 4,565 | 11,454 / 11,481 | 4,811 / 4,893 | 11,454 / 11,481 |
| Sin filtros | 016 | 0,378 / 0,380 | 4,393 / 4,596 | 0,363 / 0,376 | 4,444 / 4,714 | 4,444 / 4,714 |
| Meses completos | 015 | 7,398 / 7,466 | 3,446 / 3,454 | 7,545 / 7,667 | 3,688 / 3,828 | 7,545 / 7,667 |
| Meses completos | 016 | 0,365 / 0,376 | 3,326 / 3,355 | 0,326 / 0,373 | 3,321 / 3,421 | 3,321 / 3,421 |
| Enero parcial | 015 | 0,551 / 0,598 | 0,483 / 0,534 | 0,654 / 0,679 | 0,598 / 0,640 | 0,654 / 0,679 |
| Enero parcial | 016 con 015 | 0,563 / 0,592 | 0,487 / 0,535 | 0,631 / 0,651 | 0,598 / 0,613 | 0,631 / 0,651 |

La publicación sintética de generación 2 probó alta, corrección
retroactiva, traslado de factura, anulación y borrado autorizado. El
intervalo sintético de septiembre y octubre reconcilió 15,98 en ventas,
tres facturas y dos productos. Un producto vendido en ambos meses
registró tres facturas aun con dos líneas en una misma factura. Un
ensayo separado cambió categoría, marca y estados aprobados, forzó una
reconstrucción completa y probó el rechazo de una generación vigente
con escrituras posteriores al refresco.

Un lector READ COMMITTED pasó de ver puntero 1 y agregado 1 a ver
puntero 2 y agregado 2 al confirmar el escritor. Un lector REPEATABLE
READ conservó los datos de la generación 1 hasta terminar su
transacción. Cada observación incluyó puntero, agregado y resultado de
Productos en la misma consulta. La prueba revirtió un refresco
incremental a un savepoint y después la publicación completa, rechazó
un llamado obsoleto y verificó que el reintento de la generación 2
conservó las mismas filas. La reversión de la migración restauró los
dos hashes de la 015, retiró el esquema y los disparadores, y preservó
la respuesta de Productos para los datos sintéticos de generación 2.

| Estructura | Heap G1 | Índices directos G1 | TOAST con su índice G1 | Total G1 | Total G2 |
|---|---:|---:|---:|---:|---:|
| `monthly` | 5.431.296 | 3.973.120 | 8.192 | 9.445.376 | 16.728.064 |
| `current` | 8.192 | 16.384 | 0 | 24.576 | 24.576 |
| `dirty` | 8.192 | 16.384 | 8.192 | 32.768 | 32.768 |
| **Total** | **5.447.680** | **4.005.888** | **16.384** | **9.502.720** | **16.785.408** |

Cifras en bytes. El total incluye FSM y VM además de las estructuras
detalladas. La G1 ocupa 9,063 MiB y contiene 79.660 filas en veinte
meses. La G2 contiene 79.671 filas en veintidós meses y ocupa 16,008 MiB
después de las pruebas que incluyen reconstrucciones y rollback. Las
páginas asignadas pueden persistir aunque se reviertan las filas. La
proyección desde la G1 es de aproximadamente 5,44 MiB por otros doce
meses de igual densidad, antes de bloat. La inicialización observó
781.693.244 bytes de archivos temporales escritos; la prueba combinada
de refresco, rollback y validación de generación 2 observó 83.239.998
bytes. Son escrituras acumuladas medidas por PostgreSQL. El pico
simultáneo de espacio y la capacidad oficial siguen pendientes.

El runner de ciclo de vida repite en transacciones reversibles la
inicialización de generación 1, la actualización incremental y la
reconstrucción total. Se ejecuta después de las comprobaciones HTTP
y de revertir la 016. Restaura dentro de cada transacción la fixture
sintética de generación 1 y revierte toda la preparación al final.

```bash
bash scripts/benchmarks/query_optimization/run_monthly_lifecycle.sh "$d"
```

| Operación SQL | Mediana | Máximo | Filas observadas |
|---|---:|---:|---:|
| Inicialización G1 | 13,425 s | 13,464 s | 79.660 |
| Actualización incremental G2, tres meses | 0,723 s | 0,729 s | 79.671 |
| Reconstrucción completa G2 | 13,519 s | 13,875 s | 79.671 |

En cada uno de los tres ensayos del ciclo se rechazó el recibo de
generación 1 una vez avanzado el puntero a 2, y `ceiba_api` siguió
viendo doce tablas en la monitorización. Cada ensayo escribió
1.604.185.192 bytes en 37 archivos temporales acumulados entre las tres
operaciones y sus verificaciones. PostgreSQL revirtió las tres
transacciones de ensayo. Permaneció la 015 con la generación 2 sintética
para el contenedor local.

Ruff aprobó lint y formato. Pasaron las pruebas de proxy, refresco y
transporte del frontend. La suite Python volvió a registrar 668
aprobadas, 141 omitidas y los dos fallos preexistentes de
`verify_approval` registrados con su evidencia del commit base.

[Mediciones, conciliaciones y verificaciones](../evidence/d23-4-3-monthly-016.json).
