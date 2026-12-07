# Ceiba Retail Analytics

Dashboard académico de Ceiba Retail Lakehouse. Los informes conservan los nueve
contratos de [la API](../backend/ENDPOINTS.md). Responsabilidad funcional de
Juan David Guzmán Pérez. Josué coordina IAM, activación de rutas y alojamiento.

## Acceso y proxy

El navegador consulta rutas del mismo origen de Next.js. El servidor Node.js
valida la sesión y permite únicamente `GET` en las rutas de la tabla de permisos
y en `/api/health`. La salud es pública. Los destinos se construyen a partir de
una lista fija bajo el host oficial y el stage `/dev`. Los siete informes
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

Hay límites de 12 intentos de inicio y 180 consultas autenticadas por minuto y
proceso. Los contadores se reinician en arranques y son independientes entre
réplicas. Para una publicación accesible por Internet, Josué debe configurar
límites distribuidos en el perímetro, especialmente para `POST /api/session`,
y validar que la plataforma y el presupuesto admitan esa protección. La cuota
local es compartida y puede agotarse entre asistentes.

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

La estrategia propuesta es OIDC del alojamiento y `sts:AssumeRoleWithWebIdentity`.
Josué debe limitar la confianza IAM al emisor, audiencia y sujeto exactos del
proyecto, servicio y entorno autorizados. En Vercel, el token del runtime llega
dentro del contexto de la petición. Hace falta integrar el proveedor oficial de
Vercel (`@vercel/oidc-aws-credentials-provider`) con el firmante y verificar el
intercambio y renovación en el plan elegido. La cadena estándar de Node no lee
ese header por sí sola. [Vercel OIDC y AWS](https://vercel.com/docs/oidc/aws).

Render ofrece OIDC administrado en Pro o superior e inyecta
`AWS_WEB_IDENTITY_TOKEN_FILE` con `AWS_ROLE_ARN`. Esta modalidad corresponde a
la cadena estándar implementada. Debe verificarse disponibilidad, contrato de
renovación y presupuesto antes de elegir ese alojamiento. [Render OIDC](https://render.com/docs/oidc).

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

Si el entorno local bloquea el puerto interno de Turbopack, la configuración
también permite `npm run build -- --webpack` con el mismo procesador Tailwind.
