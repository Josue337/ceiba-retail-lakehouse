# D23.4 · Preparación de API Gateway y Lambda

El merge local `8a5017f3fcb00a408ebaf697ecd02d55743e02f1` integra
`origin/pr-20` (`aa542ed`) sobre Gold físico `50b44b9`. El código de Juan
y sus seis commits forman parte del historial. Los cambios D23.4 quedan
en el árbol de trabajo para revisión.

## Artefacto y configuración

El ZIP local queda en `dist/d234/lambda/backend-lambda.zip`, junto con
`manifest.json`. Dos compilaciones desde el merge produjeron el mismo ZIP
y manifiesto. Los cinco archivos backend empaquetados coinciden byte a
byte con el PR. SHA-256
`0d2abb6ff02041afce6404e05903a420928d04df2bf7f3074803fd888f2aab04`.
Tamaño de 21.994.031 bytes comprimidos y 35.879.026 bytes descomprimidos.
El manifiesto contiene las versiones y hashes de los wheels, la versión
de zlib y la CA `botocore/cacert.pem` con ISRG Root X1 verificada.

La selección propuesta se guarda localmente en
`dist/d234/review/api.tfvars.json`. Activa `d234_release` y
`analytical_routes_enabled`, y desactiva `d22_release` y `summary_only`.
Lambda sigue en Python 3.11 x86_64, 256 MiB, 25 s y
`backend.handler.lambda_handler`. Conserva Secrets Manager, CloudWatch,
TLS `verify-full` y channel binding `require`. El monitoreo ejecuta
`SELECT dw.lakehouse_status()` por la conexión PostgreSQL de la API.

## Plan y recuperación

El plan con refresh se generó con el estado vigente, los tfvars automáticos
existentes, el archivo final `d233-seal.tfvars.json` y la selección D23.4.
El correo del presupuesto se leyó del estado sin mostrarlo. El directorio
local `dist/d234/review/` contiene el plan binario `d234.tfplan`, su revisión
`d234.review.json` y la comprobación del sello `s3-drift.json`. El plan
binario y el log son archivos privados.

- Ocho permisos Lambda nuevos, con un ARN por GET y ruta en `dev`.
- Tres cambios en sitio en Lambda, la API REST y el stage `dev`.
- Un reemplazo del deployment, con creación previa al borrado. La API
  `y7s7070fsb`, la URL y el stage conservan su identidad.
- El refresh detectó una diferencia en la copia del atributo `policy` del
  recurso bucket. La política refrescada coincide con la política sellada
  D23.3 y con el recurso de política administrado. Ambos recursos S3 tienen
  acción `no-op`. El plan conserva los demás recursos del Lakehouse y el
  presupuesto de 20 USD.

Para recuperación, usar `dist/d22/api.tfvars.json` junto con los parámetros
finales de D23.3. Ese selector restaura `d22_release=true` y
`summary_only=true` con el ZIP anterior aprobado, SHA-256
`74433dd439ec2b0987c98c53de4c176e296bc61d718c054cf6dde67d9f6d066e`.
Tras un eventual despliegue D23.4, generar un plan nuevo de recuperación
para actualizar Lambda y devolver `dev` al contrato de Health y Summary.
Revisar ese plan según el estado vigente antes de solicitar autorización.

## Validación tras la autorización

Ejecutar desde el repositorio una vez desplegadas las diez rutas.

```bash
uv run python -m scripts.d234_check_api --profile ceiba --db-service ceiba_dw_admin --confirm-deployed
```

El servicio libpq debe tener permiso de lectura de los hechos y dimensiones.
Como alternativa puede usarse `--db-secret-id` con el ARN del secreto ETL
existente y `--db-secret-version` con el VersionId aprobado de D23.3. La
validación usa una transacción de solo lectura, TLS con verificación de host y
channel binding. Hace solicitudes secuenciales espaciadas 650 ms, publica
ruta, caso, código, latencia y bytes, y aplica límites de 15 s y 4,5 MB.
Reconcilia julio y agosto de 2026 con SQL independiente sobre facturas
aprobadas y pagos agrupados por factura.

Neon confirmó las nueve firmas, `CONNECT` y `USAGE` efectivos para
`ceiba_api`, `EXECUTE` restringido y ausencia de privilegios comerciales
directos. Las funciones tienen `SECURITY DEFINER` con
`search_path=pg_catalog, pg_temp`. El puntero y recibo Gold coinciden con la
evidencia D23.3 y la regla vigente es `E`.

## TLS y Vercel OIDC

AWS reportó `TLS_1_0` y el dominio regional `execute-api` habilitado.
Para una revisión posterior, proponer
`SecurityPolicy_TLS13_1_2_2021_06` en modo `BASIC` para conservar clientes
TLS 1.2 y 1.3 en la URL actual. Validar Health y SigV4 desde el proxy antes
de evaluar el modo `STRICT`.
[Políticas regionales](https://docs.aws.amazon.com/apigateway/latest/developerguide/apigateway-security-policies-list.html) ·
[Migración del modo de acceso](https://docs.aws.amazon.com/apigateway/latest/developerguide/apigateway-security-policies.html).

El Team Slug confirmado es `ceiba-retail`. Faltan el nombre del proyecto,
`iss`, `aud`, `sub` y el entorno autorizado, que se cotejarán en Vercel.
El futuro proveedor IAM usará el issuer confirmado y un rol dedicado con
`sts:AssumeRoleWithWebIdentity` y coincidencia exacta de `aud` y `sub`.
Su única política de permisos concederá `execute-api:Invoke` a los nueve
ARN exactos `arn:aws:execute-api:us-east-2:<cuenta>:y7s7070fsb/dev/GET/<ruta>`
de las rutas IAM en [ENDPOINTS.md](../../backend/ENDPOINTS.md). El proxy de
Next.js consume el ARN del rol mediante `AWS_ROLE_ARN` y solicita
credenciales temporales a STS.
[Contrato frontend](../../frontend/README.md) · [Vercel OIDC con AWS](https://vercel.com/docs/oidc/aws).
