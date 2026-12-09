# D23.5.2 · Orquestación local de septiembre

El lote 03 original sigue reservado para la sustentación. Esta intervención
implementó y probó la infraestructura con datos sintéticos y AWS simulado.
La configuración predeterminada deja los recursos y permisos de septiembre
deshabilitados.

## Flujo y contratos

La máquina **Standard** arranca solo con `StartExecution` explícito. El
nombre es un UUID hexadecimal de 32 caracteres. La entrada contiene un
único campo `authorization` con `key`, `version_id` y `sha256`. La llave
es `manifests/september-workflow/<nombre>/start.json`. El documento contiene
`execution`, `revision`, `stage`, `expires_at`, `candidate`, `versions`,
`reception` y `launch_bronze`. La identidad de Landing conserva exactamente
el contrato regional y su SHA-256, separado del documento de ejecución.

| Estados | Operación |
|---|---|
| `PublishLanding` | Lambda de ingesta coteja aprobación, versiones, tamaños, SHA-256, inventario, encabezados, formatos y conteos. Usa la reserva y la publicación create-only existentes. |
| `Prepare-bronze` → `Verify-bronze` | Invoca el job incremental y verifica en DynamoDB el vínculo con Landing. Lee el manifiesto de Bronze exacto y comprueba las siete tablas, esquemas, conteos e inventario Parquet. La publicación sólo es visible para el flujo tras el control PUBLISHED. |
| `Prepare-silver` → `Verify-silver` | Espera la decisión independiente. Coteja el input v2 con histórico, 01 y 02 fijados al activar, 03 verificado y cuarentena vacía. Usa el entry point y la aprobación Silver existentes. Verifica CURRENT y RUN de generación 2, las 17 tablas y el inventario Parquet. |
| `Prepare-gold` → `Verify-gold` | Vincula el Silver exacto a la aprobación Gold de generación diferencial. Verifica la huella, CURRENT y RUN, los 12 Parquet lógicos y la referencia Silver. El DW conserva su transacción y mecanismo de recuperación. |
| `VerifyCatalog` → `PublicationComplete` | Espera la constancia del recibo PostgreSQL y conteos del operador. Relee los manifiestos y los inventarios. Comprueba sellos y las 29 definiciones del catálogo en estado ready. |

Cada tramo usa `Start-*`, `WaitJob-*`, `Poll-*` y `Verify-*`. La Lambda
de control es de solo lectura y espera decisiones S3 cada 30 segundos.
Verifica las versiones de los documentos de aprobación de los jobs, junto
con expiración, revisión y predecesor. Los estados transportan referencias,
huellas, IDs y estados. Los valores de secretos se resuelven en Glue.
La salida final contiene la generación, las referencias y la base Athena.

Silver y Gold usan los controles, fencing y claves existentes. Para Gold,
el modo septiembre retira únicamente las tres referencias protegidas de
Silver generación 1. La Lambda construye esas tres referencias a partir del
Silver confirmado y exige la aprobación vigente. El resto de los argumentos
protegidos conserva su precedencia. El entorno del driver queda protegido
también. La variable `gold_monthly_aggregates_enabled` es falsa por defecto.
Activarla solo en D23.5.3, tras aplicar 015 y 016, inicializar y conciliar
los agregados de G1 y revisar capacidad y latencia.

### Identidades y permisos

- El rol operador recibe los siete nombres exactos del contrato en
  `reception/september/<recepción>/<nombre>`, inicia la máquina y lee su
  ejecución. La recepción no tiene evento de procesamiento.
- Un principal distinto asume el rol de aprobador de la máquina y escribe
  sus cuatro documentos create-only. La política de bucket deniega a otros
  principales la escritura de esos documentos, y deniega la eliminación
  de las referencias protegidas. El publicador Silver y los aprobadores
  propios de Silver y Gold conservan sus roles existentes.
- La Lambda Landing lee versiones de recepción y de su aprobación, escribe
  solo las ocho llaves de Landing y modifica el control `lote_03`. Para
  un HEAD ambiguo usa ListBucket con prefijo exacto y máximo de una llave.
  La Lambda de control lee las publicaciones, las decisiones, los controles,
  los estados Glue y el catálogo. Su rol carece de escritura y acceso a secretos.
- La máquina invoca las dos Lambdas y puede iniciar únicamente los tres jobs
  declarados. La consulta Glue se limita a esos ARN mediante el rol de control.
  Solo las acciones de entrega de logs de Step Functions que requieren
  `Resource = "*"` usan ese alcance. Los logs de error tienen siete días
  de retención y excluyen datos de ejecución.
- Bronze y Silver reciben políticas separadas para lote 03, sin combinar
  los maestros nuevos con lotes anteriores. Bronze acota los nombres al
  contrato, las tablas al run de septiembre y las dos tablas DynamoDB a
  la partición `lote_03`. Silver recibe el permiso versionado para el
  manifiesto y los Parquet del run que resuelva el control Bronze y para
  el manifiesto Landing, sin lectura de los CSV. Gold puede leer versiones
  solo del run Silver de septiembre configurado además de su alcance previo.
  Las versiones que nacen en la ejecución se cotejan en el código con las
  aprobaciones y controles. El rol que sella el bucket queda fuera del flujo.

## Runbook para la sustentación

Ejecutar esta sección solo con la autorización operativa de la sustentación.
Usar archivos privados fuera del repositorio y las sesiones de cada rol
independiente.

### Preparar el release

1. Verificar en `us-east-2` el bucket, versionamiento, protección vigente y
   presupuesto. Resolver cualquier RUN o lease pendiente. Registrar los dos
   CURRENT oficiales de generación 1, su huella y sus recibos, y recuperar las
   tres referencias Bronze originales del input Silver publicado. Revisar
   ambos roles de aprobación y la ruta de lectura para el recibo PostgreSQL.
2. Preparar protección de candidatos con los procedimientos existentes.
   Construir desde una revisión aprobada común y conservar los recibos S3
   de los artefactos. Para Bronze, ejecutar el builder desde esa revisión.
   Para Gold, usar el wheelhouse aprobado por `uv.lock`.

   ```bash
   uv run python -m scripts.build_bronze_incremental_glue_bundle --output-dir "$work/bronze"
   uv run python -m scripts.build_silver_release --revision "$revision" --output-dir "$work/silver"
   uv run python -m scripts.build_gold_release --revision "$revision" --wheelhouse "$wheels" --output-dir "$work/gold"
   uv run python -m scripts.build_september_workflow "$work/ceiba-september.zip"
   ```

   Bronze necesita el script y ZIP. Silver necesita el script, ZIP y
   `release.json`. Gold necesita script, ZIP, wheels ZIP y `release.json`.
   Terraform publica ambas Lambdas a partir del ZIP local y su SHA-256
   revisado. El ZIP incluye el SDK fijado en `uv.lock` y admite
   `--wheelhouse` para reconstrucción sin red. Verificar `PutObject.IfNoneMatch`
   y los dos handlers en Python 3.11 con el ZIP extraído y un intérprete
   aislado. Ambas funciones usan el pool regional sin reserva dedicada.
3. Conservar las variables operativas y preparar un archivo separado de
   activación. Configurar `september_workflow` con revisión común,
   `artifact_path`, `artifact_sha256`, los dos ARN de rol de distinto
   principal, `silver_id`, `gold_id`, huellas predecesoras G1 y el mapa
   `prior_sources` exacto de histórico, 01 y 02. Incluir la referencia
   exacta `quarantine` de autorización vacía. Los tres jobs deben usar la
   revisión declarada, Silver y Gold con al menos 30 minutos y Gold en UTC.
   Solo un plan autorizado puede activar estos cambios. Verificar que los
   cambios de jobs y política dejan intactos API, Vercel, los sellos
   previos y las restantes configuraciones. Mantener el flag mensual
   deshabilitado hasta completar D23.5.3.
4. Exportar `september_workflow` y el output sensible
   `september_approval_settings` a archivos privados para construir
   borradores. Configurar sesiones para los roles ARN entregados por el
   primer output y para los operadores Silver, Gold y catálogo ya existentes.

### Capturar, recibir y arrancar

1. Confirmar con el custodio el perfil regional y con el responsable
   financiero que `VR_BRUTO` representa subtotal antes de descuentos e IVA.
   Usar el procedimiento D23.5.1 y capturar solo cuando se autorice.

   ```bash
   uv run python -m pipelines.ingestion.ingest_incremental \
     --batch lote_03 --data-dir "$origen_autorizado" --enable-september \
     --september-profile "$perfil_confirmado" > "$work/capture.json"
   ```

2. El aprobador revisa `authorization_candidate` y `candidate_sha256`.
   Solo entonces el operador carga cada archivo a
   `reception/september/<recepción>/<nombre-exacto>`. Usar PUT de una sola
   parte, `If-None-Match: *`, SSE-S3, owner esperado y checksum SHA-256
   del archivo. Guardar los siete VersionId devueltos. Si un PUT queda
   incierto, pedir a un lector autorizado que compruebe la versión y el
   checksum, siguiendo la identidad aprobada. Mantener la tabla de
   metadatos fuera del estado. Para cada archivo aprobado puede usarse:

   ```bash
   aws --profile "$perfil_operador" --region us-east-2 s3api put-object \
     --bucket "$bucket" --expected-bucket-owner "$owner" \
     --key "reception/september/$recepcion/$nombre" --body "$archivo" \
     --server-side-encryption AES256 --if-none-match '*' \
     --checksum-sha256 "$sha256_base64"
   ```

3. El aprobador entrega `start.fields.json` con `candidate` (del informe),
   `versions` (mapa exacto de nombre a VersionId), `reception` y
   `launch_bronze: true`. Este rol publica solo el documento generado.
   Para todos los documentos create-only, usar la cláusula PUT anterior
   con la sesión que tenga el permiso correspondiente, la llave impresa
   por el generador y el SHA-256 del documento.

   ```bash
   uv run python -m scripts.september_workflow gate \
     --settings "$settings" --stage start --execution "$execution" \
     --fields "$work/start.fields.json" --expires-at "$expires_epoch" \
     --output "$work/start.json"
   aws --profile "$perfil_operador" --region us-east-2 stepfunctions start-execution \
     --state-machine-arn "$machine_arn" --name "$execution" \
     --input "file://$work/start-request.json"
   ```

   Crear `start-request.json` con `{"authorization":{"key":"...","version_id":"...","sha256":"..."}}`
   usando la llave, el VersionId devuelto y el hash generado. Conservar el
   ARN de ejecución. Usar el historial solo para obtener salidas compactas
   de las verificaciones y el JobRunId. Nunca introducir archivos ni secretos
   en el historial.

### Autorizar Silver y Gold dentro de la misma ejecución

1. Extraer el contexto compacto que sale de `Verify-bronze` o de
   `Prepare-bronze` si la publicación ya estaba confirmada.
   Generar Silver v2, publicarlo con el rol publicador Silver en su llave
   por contenido, y convertir el recibo en un JSON de tres campos
   `manifest_key`, `manifest_version_id` y `manifest_sha256`.

   ```bash
   uv run python -m scripts.september_workflow silver-input --settings "$settings" \
     --input "$work/bronze-context.json" --output "$work/silver-input.json"
   uv run python -m scripts.september_workflow approval --settings "$settings" \
     --stage silver --input "$work/silver-input-ref.json" \
     --expires-at "$expires_epoch" --output "$work/silver-approval.json"
   ```

   El aprobador Silver coteja las tres referencias anteriores, Bronze 03, la
   cuarentena vacía y CURRENT G1. Publica con su rol propio en la llave impresa.
   El aprobador de la máquina publica la decisión `silver.json` con
   `launch: true`, `input` (la referencia exacta del input) y
   `approval` (solo `version_id` y `sha256` del documento Silver).
   Usar el generador `gate` con `--stage silver`. La máquina verifica
   ambos documentos antes del arranque.
2. Tras `Verify-silver`, extraer la referencia exacta de su publicación
   y crear el documento Gold con el mismo comando `approval`, usando
   `--stage gold --input "$work/silver-ref.json"`. El aprobador Gold
   contrasta el predecesor G1 en el control, la revisión y las versiones
   protegidas. Publicar con su rol propio y luego generar `gate --stage gold`
   con `launch: true` y `approval` (versión y SHA-256 de esa aprobación).
   Para Gold, la referencia Silver proviene del estado verificado de la
   máquina. El rol del flujo no acepta argumentos aportados por el operador.

### Verificar el recibo, sellar y reconciliar

1. Tras `Verify-gold`, obtener las dos referencias confirmadas. Un operador
   con acceso aprobado verifica el recibo antes de catalogar. El servicio
   libpq queda local y la conexión se abre en modo de solo lectura con TLS.

   ```bash
   uv run python -m scripts.september_workflow receipt --settings "$settings" \
     --input "$work/gold-ref.json" --db-service "$servicio_lectura" \
     --output "$work/gold-receipt.json"
   ```

2. Previsualizar con `scripts.catalog_silver_gold_athena` usando
   `--bucket`, `--bucket-owner`, `--silver-control-table`,
   `--gold-control-table`, `--silver-reference` y `--gold-reference`.
   Usar los `sealed_paths` que devuelve para **ampliar** el conjunto
   efectivo de `athena_sealed_paths`. El operador autorizado conserva
   todos los sellos anteriores y revisa el diff completo de la política
   para evitar reemplazos accidentales. Confirmar solo con autorización
   separada. La Lambda verifica el sello con lectura de política.
3. Registrar primero la nueva base versionada con `--apply`.

   Después, previsualizar con `--stable-layers` y revisar
   las 29 operaciones previstas. Las bases estables Silver
   y Gold deben conservar permisos predeterminados vacíos.

   Durante una ventana sin consumidores del catálogo estable,
   ejecutar `--apply --stable-layers` para actualizar las
   referencias de las 17 tablas Silver y 12 Gold a G2.

   Ante un fallo parcial, mantener suspendido el consumo
   del catálogo estable y repetir la publicación autorizada
   después de verificar las referencias oficiales.
   No eliminar G1 ni sus sellos históricos.

   Verificar las 29 definiciones estables antes del gate final.

   Ejecutar en Athena los `count(*)` de las 29 tablas
   y confrontarlos con `rows` del plan. Conciliar los
   hechos Gold contra Silver y Neon con sumas Decimal.
   Agregar ventas y pagos por separado para evitar
   multiplicar registros.

4. Publicar `gate --stage final` con `silver`, `gold`, `receipt` y
   `reconciled`. Los primeros dos campos son las referencias. `receipt`
   contiene la constancia de solo lectura del paso 1. `reconciled`
   contiene el mapa medido de conteos. La máquina compara ese mapa
   y valida que la base esté ready, con 17 tablas Silver y 12 Gold.
   Tras el éxito, comprobar que `/lakehouse/status` y las consultas de
   control del dashboard reflejan la publicación, y refrescar el cliente.

### Fallos y recuperación

- Ingesta valida todo antes de reservar Landing. Un fallo durante las
  escrituras puede dejar objetos create-only en S3. El control solo llega
  a PUBLISHED tras confirmar todo. Resolver el estado y el lease antes
  de autorizar otra ejecución. Si la identidad coincide, reusar la misma
  recepción versionada con un nombre nuevo de ejecución y una nueva
  decisión independiente.
- Un job terminal FAILED, TIMEOUT, STOPPED o un arranque de resultado
  desconocido lleva a verificar la publicación. Si no existe, la máquina
  falla y requiere intervención. La máquina no reintenta `StartJobRun`.
  Antes de reanudar, verificar JobRunId, estado real, controles y huella,
  y esperar la expiración o resolución del lease. Detener la máquina no
  cancela automáticamente un job iniciado con la integración SDK.
- Si Gold deja un COMMIT de resultado desconocido, revisar el recibo y
  CURRENT PostgreSQL antes de cualquier nuevo arranque. Si PostgreSQL
  confirmó y DynamoDB no finalizó, autorizar un nuevo intento Gold para la
  misma identidad con un nuevo `gold_id`. Fijar `gold_receipt_id` al
  propietario del recibo observado para permitir leer esa ruta exacta.
  La recuperación existe en el publicador y conserva sus validaciones. Si
  Silver o Gold tienen staging parcial, un intento nuevo requiere otro ID
  tras revisar el estado. Mantener el `silver_id` original si ya publicó.
- Ante fallos de catálogo, usar las mismas referencias y repetir únicamente
  el sellado autorizado o la catalogación idempotente del script. Si la
  máquina terminó, iniciar una nueva con `launch_bronze: false` y decisiones
  Silver y Gold `launch: false`, `approval: null`, conservando la entrada
  exacta Silver. El flujo vuelve a verificar los controles y salta los
  arranques. Aprobar el punto final después de terminar la catalogación.
- La expiración, un inventario incompleto, un predecesor distinto o una
  cuarentena inesperada requieren revisión. No reusar documentos vencidos,
  relajar filtros ni forzar el puntero. Ejecutar los reintentos comerciales
  con nuevas decisiones del aprobador y las mismas garantías oficiales.

## Ventana y costo estimado

Silver G1 registró unos 20 minutos y Gold unos 6. Sus timeouts de release
son 30 minutos o más según el plan revisado. Bronze conserva el perfil de
2 workers y 15 minutos en la configuración anterior. Step Functions
permite hasta 3 horas con esperas de 30 segundos. Reservar una ventana
estimada de 45 a 90 minutos contando las intervenciones humanas y las
consultas de conciliación. El volumen regional y la duración G2 quedan
pendientes de la captura autorizada.

Con el supuesto de 2 DPU para Bronze durante 15 minutos y 4 para Silver
y Gold durante 30 minutos cada uno, el techo de cómputo de esos tres
intentos es 4,5 DPU-h. A una tarifa de planificación de 0,44 USD/DPU-h
serían 1,98 USD antes de S3, logs, DDB, Lambda y Athena. Son supuestos
para revisar en el presupuesto de 20 USD, sin verificación de tarifa
ni de cuota oficial durante esta intervención. La Lambda Landing usa
10 GiB de memoria y 895 s de timeout. Mantiene los bytes en memoria
durante la validación y la publicación de los siete archivos, cada uno
limitado por el contrato a 512 MiB. Usa el temporal básico. La Lambda de
control usa 1 GiB y 300 s. Validar el margen operativo con los metadatos
reales al autorizar, especialmente duración de la conversión y red.

## Evidencia local y pendientes

- Pytest dirigido registró **244 aprobadas, 4 omitidas por falta de
  PySpark y 3 deseleccionadas**. Incluyó la publicación de Landing
  sintética, la verificación de los tres tramos con AWS simulado, el
  rechazo de referencias y generaciones inconsistentes, y la
  recuperación tras un sello faltante. El simulador comprueba decisiones
  y contratos. La ejecución gestionada de Step Functions y Glue queda
  por verificar en una intervención autorizada.
- Terraform 1.17.2 y el proveedor AWS simulado 6.74.0 aprobaron **17
  planes**. Los dos planes de septiembre se repitieron tras el ajuste
  de lectura versionada de staging y aprobaron. La prueba usó una copia
  temporal, un espejo local y un socket Unix, sin backend ni credenciales.
  Sigue el aviso preexistente de deprecación de `expected_bucket_owner`.
- Ruff, su verificación de formato, Terraform fmt y `git diff --check`
  pasaron. Dos builds del ZIP de Lambdas produjeron los mismos
  149.533 bytes y SHA-256
  `bc0c0e940dec409a3b2e323f04e1841ecb2159c9d399e4cf7ecf3c5a683cd225`.
  Ambos handlers se importaron desde el ZIP sin PySpark ni psycopg.
  Los empaquetados Glue para publicar se construirán desde la revisión
  que se autorice después de integrar estos cambios.
- Antes de habilitar quedan la revisión de los VersionId y roles
  operativos, la comprobación del SDK y las cuotas oficiales, y las
  autorizaciones para release, capacidad de Neon y sellado. D23.5.3
  conserva las migraciones e inicialización mensual pendientes.

El árbol quedó local sobre `ae2a660c69885fb758a40db6ad5aebf4ba989447`
en `feat/d23-final-integration`, sin commit, merge ni push. Durante
D23.5.2 no se realizaron operaciones remotas, no se accedió al lote 03
original y no se modificaron el estado ni los tfvars operativos.

## Preparación D23.5.3.A/B.1

- `silver_candidate_revision` permite preparar el release nuevo con el
  job activo y sus VersionId y SHA-256 actuales. Incluir la revisión
  oficial anterior en `silver_retained_revisions` para seguir protegiendo
  sus objetos y su cuarentena después de cambiar de release. Gold conserva
  la revisión anterior con `gold_candidate_revision` al cambiar `gold_bundle`.
- El plan real de preprotección Silver/Gold actualiza ocho políticas en
  el sitio. Mantiene la API, OIDC, referencias de secretos, jobs y sellos
  G1. Preprotección usa `september_workflow=null` y
  `gold_monthly_aggregates_enabled=false`. El plan definitivo necesita
  las versiones S3 verificadas y dos principales IAM independientes.
- La política se compacta uniendo únicamente denegaciones con predicados
  idénticos y quitando recursos ya cubiertos por el mismo predicado. El
  JSON UTF-8 baja de 23.254 a 22.528 bytes con G1 y llega a 22.761 bytes
  con dos sellos G2 sintéticos. Terraform bloquea el plan si supera
  20 KiB. D23.5.3.A/B.2 verificó los prefijos y resolvió este límite con
  la extensión explícita de las guardas de artefactos.
- La serialización de Landing usa la reserva condicional, los leases y
  `IfNoneMatch: *`. Glue conserva una ejecución concurrente por job.
  Los controles de publicación rechazan un segundo propietario o una
  identidad incompatible y verifican fencing antes de confirmar.
- Josué ejecuta la preprotección y configura el futuro rol de operador
  con confianza exclusiva en el principal de operación aprobado. El
  aprobador independiente usa otro principal y asume el rol que publica
  los cuatro gates create-only. Ninguno necesita asumir el rol del otro.
  El rol de Step Functions invoca las Lambdas y los jobs acotados. La
  política de bucket exige el principal aprobador para escribir los gates.
- Publicar el código solo con autorización independiente y comprobar
  los SHA-256 y VersionId devueltos. La cuarentena requiere otra decisión
  Silver. El documento debe coincidir con `EMPTY_QUARANTINE`, incluyendo
  `keys: []`. Si hay descartes pendientes, detener la aprobación. El
  documento vacío no habilita ninguna exclusión ni autoriza una ejecución.

## Protección por prefijo D23.5.3.A/B.2

`release_only_prefixes` acepta prefijos exactos de revisión Silver y Gold
que contienen artefactos incluidos en la configuración de protección.
Incluir cada prefijo únicamente después de cotejar todas las versiones,
marcadores de borrado y cargas multipart con el inventario permitido.
Mantener temporales, eventos Spark, publicaciones, CURRENT y aprobaciones
en sus rutas separadas. Reservar cada prefijo aprobado para código y
metadatos inmutables de su revisión.

El candidato incluye cuatro prefijos Silver y tres Gold. El listado S3
encontró 18 versiones correspondientes a los archivos esperados y los
dos prefijos candidatos vacíos. Las denegaciones adicionales exigen el
publicador existente y `If-None-Match: *` para PUT y deniegan borrado de
objetos y versiones de cualquier llave dentro de los siete prefijos.
Los permisos de los publicadores siguen limitados a llaves concretas.
Leer y verificar versiones anteriores, repuntar el job a un release
previo y publicar aprobaciones en sus propias rutas conserva el alcance
anterior.

El JSON UTF-8 ocupa 15.094 bytes con G1 y 15.327 con los sellos G2
sintéticos. El plan real de preprotección conserva los recursos activos
y actualiza tres políticas Silver, cuatro Gold y una política de bucket.
El plan definitivo requiere los recibos versionados y los dos principales
IAM confirmados. Antes de aplicar, regenerar la preprotección con el
estado vigente y obtener autorización para el plan revisado.
