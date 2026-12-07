# Ceiba Retail Analytics

Dashboard académico de Ceiba Retail Lakehouse. Los informes conservan los nueve
contratos de [la API](../backend/ENDPOINTS.md). Responsabilidad funcional de
Juan David Guzmán Pérez. Josué coordina IAM, activación de rutas y alojamiento.

## Acceso y proxy

El navegador consulta rutas del mismo origen de Next.js. El servidor Node.js
valida la sesión y permite únicamente `GET` en las rutas de la tabla de permisos
y en `/api/health`. La salud es pública. El modo oficial usa una lista fija bajo
el host de API Gateway y el stage `/dev`. El modo local conserva la lista y usa
las rutas sin ese prefijo. Los siete informes
comerciales validan fechas y filtros. Catálogo y monitoreo rechazan parámetros.
El servidor normaliza filtros, firma la misma consulta que envía y evita
redirecciones. API Gateway consulta a Lambda y el acceso a Neon queda en el backend.

La sesión de demostración usa una invitación compartida de 32 bytes aleatorios,
representada como 64 caracteres hexadecimales en minúscula. El servidor conserva
su SHA-256 y verifica el código con comparación en tiempo constante. Emite una
sesión firmada con clave independiente, nonce y expiración absoluta de dos horas.
La cookie es HttpOnly, SameSite=Strict, Secure y con prefijo `__Host-` en producción.
Inicio y cierre de sesión verifican el origen exacto. El cierre elimina la cookie
del navegador. Cambiar la clave de sesión revoca todas las sesiones existentes.
La invitación compartida carece de identidad individual, MFA, auditoría por
usuario y revocación individual. Distribúyela únicamente a los asistentes
autorizados, por un canal privado.

Los límites de 12 intentos de inicio y 180 consultas autenticadas por minuto
son compartidos dentro de cada proceso y se reinician con él. La protección
entre instancias depende de los controles de despliegue descritos abajo.

El SDK resuelve credenciales en el servidor y renueva las que tienen expiración
cuando su fuente admite renovación. El firmante Smithy usa
`execute-api/us-east-2` e incluye el token de sesión. Producción requiere
credenciales temporales y configuración válida de sesión. Los fallos de sesión
retornan 401 y los de configuración 503. Los errores del upstream se normalizan
sin reenviar mensajes de AWS, credenciales ni cabeceras de respuesta sensibles.
`MissingAuthenticationTokenException` en una solicitud firmada al destino fijo
se presenta como endpoint no disponible. Un 403 sin esa señal se conserva como
rechazo de autorización. La operación aplica un límite de espera de 15 segundos
incluida la resolución de credenciales.

## Variables del servidor

| Variable | Uso |
| --- | --- |
| `DASHBOARD_ORIGIN` | Origen exacto, sin ruta ni barra final. HTTPS obligatorio en producción. En desarrollo se admite HTTP en localhost o 127.0.0.1. |
| `DASHBOARD_ACCESS_CODE_SHA256` | SHA-256 hexadecimal del código, calculado sobre los 64 caracteres ASCII, sin salto de línea. |
| `DASHBOARD_SESSION_KEY` | Clave HMAC independiente de 32 bytes en hexadecimal. |
| `DASHBOARD_LOCAL_API` | Valor exacto `1` con `NODE_ENV=development`. Destino fijo `http://127.0.0.1:8000`. |
| `AWS_ROLE_ARN` | ARN del rol de Vercel, configurado solo en Production. |
| `AWS_ROLE_ARN`, `AWS_WEB_IDENTITY_TOKEN_FILE` | Rol y archivo de token rotativo administrado por la plataforma, si se utiliza OIDC basado en archivo. |
| `AWS_PROFILE` | Perfil local opcional con fuente temporal autorizada por Josué. |
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN` | Alternativa de prueba con tripleta temporal. El entorno de proceso no rota automáticamente. |
| `AWS_EC2_METADATA_DISABLED` | Usar `true` cuando el hosting carezca de un rol de instancia EC2. |

Usa las variables privadas de la plataforma o `.env.local` ignorado por Git.
Evita el prefijo `NEXT_PUBLIC_`, guardar secretos en Git e incluirlos en
registros. El host, región y stage oficiales están fijados en el servidor.
Configurar una fuente temporal real habilita llamadas reales a AWS y requiere
autorización del equipo.

## IAM y alojamiento

Rol dedicado del frontend con `execute-api:Invoke`, una entrada por cada ruta
activada y con la cuenta propietaria facilitada por Josué. Cada entrada empieza
por `arn:aws:execute-api:us-east-2:<AWS_ACCOUNT_ID>:y7s7070fsb/dev/GET/` y
termina con uno de estos sufijos exactos.

| Permiso inicialmente habilitable | Permisos sujetos a activación o verificación |
| --- | --- |
| `sales/summary` | `sales/temporal`, `sales/geography`, `sales/customers`, `sales/products`, `sales/payments`, `sales/targets`, `sales/filters`, `lakehouse/status` |

`health` es público. Para el rol del frontend bastan los permisos de las rutas
habilitadas. Los permisos de Lambda, Neon y Secrets Manager se administran
independientemente. Josué debe confirmar la cuenta, el ARN del rol, las rutas
realmente desplegadas con AWS_IAM, el dominio HTTPS, la fuente de credenciales y
los límites de la plataforma. La duración de la función debe permitir el timeout
del proxy y el tamaño de respuesta de los informes.

### Vercel Hobby

OIDC está incluido en todos los planes sin coste adicional. Hobby está
destinado a uso personal y no comercial. Josué debe confirmar que el proyecto
académico encaja en ese uso y que el propietario puede alojarlo desde su cuenta
personal. Hobby carece de colaboración de equipo y la integración Git no admite
repositorios privados de organizaciones. Si eso impide el despliegue, mantener
la demostración local hasta resolver el alojamiento.
[Vercel OIDC](https://vercel.com/docs/oidc) · [Hobby](https://vercel.com/docs/plans/hobby) · [Uso permitido](https://vercel.com/docs/limits/fair-use-guidelines) · [Integración Git](https://vercel.com/docs/git).

- Configurar Next.js, directorio raíz `frontend`, Node.js 24.x, instalación
  `npm ci` y build `npm run build` (Webpack). Para la prueba autorizada de esta
  rama, seleccionar `feat/powerbi-style-dashboard` como Production Branch.
  Configurar duración máxima predeterminada de 30 s y comprobar que las
  respuestas representativas caben en 4,5 MB.
  [Configuración del proyecto](https://vercel.com/docs/project-configuration) · [Duración](https://vercel.com/docs/functions/configuring-functions/duration) · [Límites](https://vercel.com/docs/functions/limitations).
- En Settings → Security, habilitar OIDC con **Team Issuer**. En IAM, registrar
  `https://oidc.vercel.com/<OWNER_SLUG>` como proveedor y
  `https://vercel.com/<OWNER_SLUG>` como audiencia. Sustituir los marcadores por
  la cuenta de AWS, el slug propietario de Vercel y el nombre exacto del proyecto.
  Usar la siguiente política de confianza para el rol dedicado.
  [Configuración oficial de Vercel y AWS](https://vercel.com/docs/oidc/aws).

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Principal": {
      "Federated": "arn:aws:iam::<AWS_ACCOUNT_ID>:oidc-provider/oidc.vercel.com/<OWNER_SLUG>"
    },
    "Action": "sts:AssumeRoleWithWebIdentity",
    "Condition": {
      "StringEquals": {
        "oidc.vercel.com/<OWNER_SLUG>:aud": "https://vercel.com/<OWNER_SLUG>",
        "oidc.vercel.com/<OWNER_SLUG>:sub": "owner:<OWNER_SLUG>:project:<PROJECT_NAME>:environment:production"
      }
    }
  }]
}
```

- Adjuntar al rol únicamente `execute-api:Invoke` para los ARN exactos de la
  tabla anterior. Verificar `AWS_IAM` en cada ruta protegida del stage `dev`.
  [Políticas IAM de invocación](https://docs.aws.amazon.com/apigateway/latest/developerguide/api-gateway-control-access-using-iam-policies-to-invoke-api.html).
- Configurar únicamente en Production `DASHBOARD_ORIGIN` con el origen HTTPS
  canónico, `DASHBOARD_ACCESS_CODE_SHA256`, `DASHBOARD_SESSION_KEY` y
  `AWS_ROLE_ARN`. Generar una invitación y una clave independientes de las
  locales con el método de abajo. Habilitar las variables de sistema de Vercel
  para disponer de `VERCEL=1` y `VERCEL_ENV=production`. Dejar sin configurar
  `DASHBOARD_LOCAL_API`, las claves AWS, los perfiles y los archivos de token.
  Vercel entrega el token al proveedor oficial desde el contexto de la petición.
  El proxy solicita sesiones STS de 15 minutos, comparte el intercambio por
  instancia y renueva al quedar un minuto. Un fallo de OIDC devuelve 503. La
  cadena estándar de AWS sigue disponible fuera de Vercel.
  [Referencia de OIDC](https://vercel.com/docs/oidc/reference) · [Variables de sistema](https://vercel.com/docs/environment-variables/system-environment-variables).

### Límites distribuidos sin contratar servicios

- **Inicio de sesión.** En Firewall → Configure, usar la única regla de rate
  limiting incluida en Hobby. Condiciones `POST` y ruta exacta `/api/session`,
  clave IP, ventana fija de 60 s, 12 solicitudes y acción `deny` (429).
  Publicar la regla antes de abrir el acceso y comprobar el 429 con solicitudes
  que lleguen a distintas instancias. El contador de Vercel es regional por IP.
  Una IP compartida comparte cuota y varias IP disponen de cuotas distintas.
  Hobby incluye un millón de solicitudes permitidas para esta función.
  [Reglas y cuotas de WAF](https://vercel.com/docs/vercel-firewall/vercel-waf/rate-limiting) · [Alcance regional](https://vercel.com/i/rate-limiting-algorithms).
- **Consultas.** Confirmar en la REST API existente los límites por método del
  stage `dev`, declarados en el repositorio con 2 solicitudes/s y ráfaga de 5.
  Comparten el control entre instancias de Next.js y protegen Lambda y el DW.
  Son objetivos de mejor esfuerzo, agregados por método, y se aplican en AWS
  después de la petición a Vercel. En una comprobación autorizada, verificar que
  un refresco concurrente de los nueve endpoint funciona y que el exceso produce
  429. Las invocaciones de Vercel y API Gateway siguen sujetas a sus cuotas y
  consumo existentes.
  [Throttling de REST API](https://docs.aws.amazon.com/apigateway/latest/developerguide/api-gateway-request-throttling.html).
- Para limitar también el tráfico de consultas antes de ejecutar funciones de
  Vercel dentro de Hobby, una opción es una sola regla compartida por IP para
  `POST /api/session` o `GET /api/sales/*` y `GET /api/lakehouse/status`.
  Una cuota compartida de 12/min deja espacio para un login y una actualización
  de nueve consultas, pero puede bloquear una segunda actualización o a
  asistentes tras la misma NAT. Por eso la propuesta para la demo usa WAF
  dedicado al login y throttling de AWS para consultas. Dos cuotas perimetrales
  independientes en un mismo proyecto exceden la capacidad de Hobby.

## Arranque local en Ubuntu WSL

Requisitos: Docker accesible desde WSL, OpenSSL, Node.js 24 y `uv` con Python
3.11. Abrir dos terminales. En la primera, crear un DW local nuevo usando el
contenedor dedicado y los SQL existentes. Si Docker requiere privilegios locales,
usar `sudo --preserve-env=POSTGRES_PASSWORD docker run` para el primer comando
y `sudo docker` para los demás.

```bash
cd /home/juanc/proyectos/ceiba-retail-lakehouse
(
  set -euo pipefail
  export POSTGRES_PASSWORD="$(openssl rand -hex 32)"
  export LOCAL_DW_PASSWORD="$(openssl rand -hex 32)"
  docker run -d --name ceiba-dashboard-dev-db \
    -p 127.0.0.1:55432:5432 -e POSTGRES_PASSWORD -e POSTGRES_DB=ceiba_dw postgres:17
  for attempt in {1..30}; do
    if docker exec ceiba-dashboard-dev-db pg_isready -h 127.0.0.1 -U postgres -d ceiba_dw; then break; fi
    if [[ "$attempt" == 30 ]]; then exit 1; fi
    sleep 1
  done
  printf "CREATE ROLE ceiba_api LOGIN PASSWORD '%s';\nCREATE ROLE ceiba_etl NOLOGIN;\n" "$LOCAL_DW_PASSWORD" |
    docker exec -i ceiba-dashboard-dev-db psql -X -v ON_ERROR_STOP=1 -U postgres -d ceiba_dw
  for sql in sql/migrations/001_*.sql sql/bootstrap/optimized_storage.sql sql/migrations/0{02..14}_*.sql; do
    docker exec -i ceiba-dashboard-dev-db psql -X -v ON_ERROR_STOP=1 -U postgres -d ceiba_dw < "$sql"
  done
  uv sync --python 3.11 --locked
  uv run --no-sync python -m backend.local_server
)
```

El DW inicial está vacío. Los informes de ventas devuelven 503 hasta que
existan la política de estados aprobados y una publicación en el DW. Para
reproducir cifras, cargar únicamente una publicación de prueba autorizada
en el contenedor local. La API escucha en
`http://127.0.0.1:8000`. El contenedor nuevo requiere un nombre libre y el
puerto 55432 disponible. Para reutilizarlo, conservar la contraseña de
`ceiba_api` en un gestor de secretos local y arrancar el contenedor con
`docker start ceiba-dashboard-dev-db`. Cargar su contraseña en
`LOCAL_DW_PASSWORD` y ejecutar solo el último comando de Python.

En la segunda terminal, generar el código y crear el archivo privado
`frontend/.env.development.local`. El bloque protege un archivo existente y
muestra solo la invitación en la terminal privada para pegarla en el login.

```bash
cd /home/juanc/proyectos/ceiba-retail-lakehouse/frontend
(
  set -euo pipefail -C
  umask 077
  access_code="$(openssl rand -hex 32)"
  access_digest="$(printf '%s' "$access_code" | openssl dgst -sha256 -r | cut -d' ' -f1)"
  session_key="$(openssl rand -hex 32)"
  printf '%s\n' \
    'DASHBOARD_LOCAL_API=1' \
    'DASHBOARD_ORIGIN=http://127.0.0.1:3000' \
    "DASHBOARD_ACCESS_CODE_SHA256=$access_digest" \
    "DASHBOARD_SESSION_KEY=$session_key" > .env.development.local
  printf 'Código de acceso local: %s\n' "$access_code"
)
npm ci
npm run dev -- --hostname 127.0.0.1 --port 3000
```

Abrir `http://127.0.0.1:3000` y usar el código de acceso. En este modo incluso
`/api/health` usa loopback. Si el backend local falla, el dashboard muestra
el error. Al terminar, detener Next.js y Python con Ctrl+C y ejecutar
`docker stop ceiba-dashboard-dev-db`.

## Actualización y consistencia

La Vista general reúne cinco KPI, siete gráficas y el mapa municipal. «Ver
detalle» abre cada informe y «Volver al tablero» mantiene la selección de
fechas, ciudad y tienda. Una barra geográfica con entrada en el catálogo puede
aplicar ese filtro. Las fechas vacías abarcan todo el período. En Metas, los
meses parciales quedan fuera del cálculo de cumplimiento.

`Actualizar datos` invalida el caché del dashboard y solicita los siete
informes con los filtros actuales, el catálogo y monitoreo. Comparte solicitudes
en curso de la misma clave y conserva los filtros. Las consultas usan
`no-store` en ambas conexiones. El botón indica actividad y fallos parciales,
y registra la última actualización completa en hora de Bogotá. Cada consulta
fallida admite reintento y las respuestas vacías tienen un estado propio.

Monitoreo identifica la publicación más reciente mediante
`latestPublication.executionId`. El control de actualización avisa si cambia
entre observaciones de monitoreo. Los otros ocho contratos carecen de un
identificador común o un mecanismo para fijar una generación. El dashboard
presenta consultas independientes y una actualización podría coincidir con una
publicación de Gold. El estado «completa» registra que las nueve solicitudes
terminaron correctamente. Para certificar una fotografía común, Josué y Juan
tendrían que acordar un contrato de versiones antes de cambiar API o Gold.

## Validación aislada

Desde `frontend/` con Node.js 24 y dependencias instaladas:

```bash
node --test --test-isolation=none tests/*.test.cjs
npm run lint
npx --no-install tsc --noEmit --incremental false
npm run build
```

El arnés Chromium usa los ejemplos sintéticos del inventario y ejecuta la
aplicación de producción sobre HTTPS local. Requiere OpenSSL, Playwright y su
Chromium instalados como herramientas de prueba. El arnés intercepta las
llamadas a la API y las teselas del mapa, y bloquea los demás destinos del
navegador. Puede recibir un módulo Playwright fuera del proyecto y un directorio
opcional de capturas.

```bash
CEIBA_PLAYWRIGHT_MODULE=/ruta/a/playwright CEIBA_EVIDENCE_DIR=tests/evidence node tests/dashboard-browser.cjs
```

Desarrollo y build usan Webpack con el procesador Tailwind existente.
