# D23.4.1 · Activación de la API y federación de Vercel

El plan presentado para aprobación usa el ZIP D23.4 de la revisión
`8a5017f3fcb00a408ebaf697ecd02d55743e02f1`. Su SHA-256 es
`0d2abb6ff02041afce6404e05903a420928d04df2bf7f3074803fd888f2aab04`.
La [preparación D23.4](d23-4-api-deployment.md) conserva el manifiesto y
documenta el ZIP anterior.

## Plan y confianza OIDC

En la cuenta AWS `646302429386` la consulta de IAM encontró disponible el
nombre del rol y ningún proveedor para el issuer de Ceiba Retail. El plan
selecciona `backend_vercel_oidc=create`. El modo `reuse` lee un proveedor
existente de esa cuenta mediante su ARN y exige que su audiencia ya esté
registrada. Terraform AWS 6.74.0 permite omitir `thumbprint_list` y dejar que
IAM gestione la huella. El documento de descubrimiento y el JWKS del issuer
se verificaron por HTTPS.
[Proveedor Terraform AWS 6.74.0](https://github.com/hashicorp/terraform-provider-aws/blob/v6.74.0/website/docs/r/iam_openid_connect_provider.html.markdown) ·
[Validación de certificados en IAM](https://docs.aws.amazon.com/IAM/latest/UserGuide/id_roles_providers_create_oidc_verify-thumbprint.html)

La confianza permite solo `sts:AssumeRoleWithWebIdentity` para el
proveedor `arn:aws:iam::646302429386:oidc-provider/oidc.vercel.com/ceiba-retail`.
Usa `StringEquals` con estos valores.

| Claim | Valor |
|---|---|
| `oidc.vercel.com/ceiba-retail:aud` | `https://vercel.com/ceiba-retail` |
| `oidc.vercel.com/ceiba-retail:sub` | `owner:ceiba-retail:project:ceiba-retail-analytics:environment:production` |

La política inline permite solo `execute-api:Invoke`. Los nueve recursos
se construyen a partir de `arn:aws:execute-api:us-east-2:646302429386:y7s7070fsb/dev/GET/`
y de las rutas AWS_IAM del [contrato API](../../backend/ENDPOINTS.md).
La salida `vercel_frontend_role_arn` se obtiene después del apply y se usa
como `AWS_ROLE_ARN` únicamente en Production.

El plan local `dist/d2341/review/d2341.tfplan` contiene 12 altas, 3 cambios
y 1 baja. Las altas son ocho permisos Lambda exactos, un deployment nuevo,
el proveedor, el rol y su política. Los cambios en sitio son el ZIP de
Lambda, el OpenAPI de la API REST y el deployment referenciado por `dev`.
Se retira el deployment anterior después de crear el nuevo. La revisión
`dist/d2341/review/d2341.review.json` incluye las acciones, la confianza
y los nueve ARN completos. La deriva observada en `policy` del bucket
coincide con los sellos D23.3, y el bucket y su política tienen acción
`no-op`. Se conservan la URL regional, TLS, throttling y los recursos del
Lakehouse. IAM y STS no agregan un cargo fijo. Las llamadas y su cómputo
se facturan según el uso de los servicios existentes.
[Precios de IAM y STS](https://docs.aws.amazon.com/IAM/latest/UserGuide/introduction.html) ·
[API Gateway](https://aws.amazon.com/api-gateway/pricing/) · [Lambda](https://aws.amazon.com/lambda/pricing/)

## Después de autorizar el plan

1. Antes de activar, confirmar el perfil `ceiba`, región `us-east-2`, SHA-256
   del ZIP y vigencia del plan guardado. El plan utiliza los tfvars
   operativos existentes, los parámetros de sellado finales D23.3 y
   `dist/d2341/review/api.tfvars.json`. Si cambió el estado, regenerar el plan
   completo y revisar otra vez sus acciones.
2. Tras el apply autorizado, leer `get-rest-api`, `get-stage` y
   `get-resources` para la API `y7s7070fsb`. Confirmar `dev`, el nuevo deployment,
   las diez rutas GET con su autorización, TLS `TLS_1_0` y throttling 2/s con
   burst 5. En `get-function-configuration` confirmar `LastUpdateStatus=Successful`
   y `CodeSha256` igual al digest binario del ZIP codificado en base64. Consultar
   solo esos campos y los metadatos de runtime necesarios.
3. Ejecutar desde el repositorio
   `uv run python -m scripts.d234_check_api --profile ceiba --db-service ceiba_dw_admin --confirm-deployed`
   o usar las opciones del secreto ETL versionado de la
   [preparación D23.4](d23-4-api-deployment.md). Debe comprobar Health 200,
   403 sin firma y 200 con SigV4 en las nueve rutas, filtros, conciliación
   SQL independiente, inventario de 12 tablas, latencia y respuesta en bytes.
4. Leer `terraform -chdir=infrastructure output -raw vercel_frontend_role_arn`.
   Con IAM consultar `get-open-id-connect-provider`, `get-role`,
   `list-role-policies`, `get-role-policy` y `list-attached-role-policies`.
   Cotejar el issuer, audiencia, confianza y política con la revisión local.
   Comprobar que la única política de permisos es `invoke-ceiba-retail-api`.
   Usar `simulate-principal-policy` para comprobar que los nueve ARN devuelven
   `allowed` y que otros stages, métodos y rutas, Health incluido, devuelven
   `implicitDeny` para ese rol. Entregar el ARN a Juan después de estas
   comprobaciones. La prueba con un token real de Production se coordina
   por separado, sin registrar el token.
5. Leer los dos registros `CURRENT` en las tablas de control de Silver y
   Gold, con `pipeline_id` igual a `ceiba-retail` y `ceiba-retail-gold`
   respectivamente. Cotejar generación 1, fingerprint y referencia del
   manifiesto con la evidencia D23.3. Confirmar los sellos S3 con la lectura
   de la política vigente y el puntero Gold con la verificación PostgreSQL
   de solo lectura ya preparada.

La futura configuración Vercel acordada es Hobby, Next.js, Node.js 24.x,
directorio raíz `frontend`, instalación `npm ci` y build `npm run build`
con Webpack. Juan conserva la validación de independencia del directorio
y las 29 pruebas de aceptación. La publicación de la rama y el despliegue
de Vercel requieren su coordinación posterior.

## Recuperación

Generar un plan nuevo con los parámetros finales de D23.3,
`dist/d22/api.tfvars.json` y `backend_vercel_oidc=disabled`. La recuperación
restaura Health y Summary con el ZIP D22. Si D23.4.1 ya se aplicó, este plan
también retira el rol y la política, y el proveedor si fue creado por esta
configuración. Revisar estas bajas explícitamente antes de solicitar una
autorización de recuperación. Los recursos de datos se conservan.

## Resultado de la activación · D23.4.2

El apply autorizado terminó con 12 altas, 3 cambios y la retirada del
deployment `w6zxn3`. El stage `dev` de `y7s7070fsb` quedó en `uad4wj`.
Lambda usa el SHA-256 previsto y conserva 256 MiB, timeout de 25 s y Python
3.11 x86_64. La API conserva `TLS_1_0`, 2 solicitudes/s y burst de 5.

El validador oficial completó los 48 GET con el perfil `ceiba`. Health
respondió 200 y las nueve rutas protegidas respondieron 403 sin firma y
200 con SigV4. Pasaron los contratos JSON, filtros, conciliación con SQL
independiente, reglas de metas e inventario de 12 tablas. La primera pasada
detectó que el validador firmaba un espacio como `+`. La codificación
`%20` corrigió el caso y el filtro vacío devolvió 400.

El ARN obtenido de Terraform es
`arn:aws:iam::646302429386:role/ceiba-retail-lakehouse-dev-vercel-frontend`.
Se cotejaron la confianza OIDC y la única política inline activa. En el
simulador IAM, incluir `aws:RequestedRegion=us-east-2` reproduce el contexto
regional que faltaba en la simulación inicial. La prueba real de STS
con un token de Production permanece pendiente.
[Contexto del simulador IAM](https://docs.aws.amazon.com/IAM/latest/UserGuide/access_policies_testing-policies.html)

Las lecturas posteriores confirmaron los sellos, 78 versiones Parquet
vigentes, 29 definiciones del catálogo y generación 1 de Silver y Gold.
El recibo PostgreSQL coincide con el original. Los futuros planes deben
combinar los tfvars operativos existentes, los sellos finales de D23.3 y
`dist/d2341/review/api.tfvars.json` para conservar la API y el rol activos.
[Evidencia de la activación](../evidence/d23-4-2-api-activation.json).
