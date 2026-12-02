# API Gateway REST regional — checkpoint 169.4.1

## Contrato e inventario

La API usa el endpoint regional de AWS en `us-east-2` con stage `dev`. El
módulo raíz usa el ARN de la función y el `invoke_arn` que ya exporta
`backend_lambda`. El único método inicial es `GET /health`, público y con
integración Lambda `AWS_PROXY`. API Gateway invoca Lambda internamente con
`POST` y entrega el evento REST proxy v1 con `httpMethod` y `path`.

La salida raíz `backend_rest_api` expone `api_id`, `stage`, `base_url`
(incluye `/dev`), `health_url` y `analytical_routes_enabled`. El objeto
completo es nulo con la API deshabilitada. Las URL vienen del stage creado
por AWS. Antes de la creación pueden aparecer como valores computados.

| Dirección relativa a `module.backend_rest_api[0]` | Inicial | Opcional |
| --- | ---: | --- |
| `aws_api_gateway_rest_api.this` | 1 | Regional y con endpoint `execute-api` |
| `aws_api_gateway_deployment.this` | 1 | Se reemplaza al cambiar el contrato |
| `aws_api_gateway_stage.dev` | 1 | `dev` |
| `aws_api_gateway_method_settings.dev` | 1 | Ajustes del stage, 2 solicitudes/s y ráfaga 5 |
| `aws_lambda_permission.route["/health"]` | 1 | Declaración en la política de la función existente |
| `aws_cloudwatch_log_group.access[0]` | 0 | 1 con `access_logs_enabled = true` |
| `aws_lambda_permission.route["/sales/summary"]`, `["/sales/temporal"]`, `["/sales/geography"]`, `["/sales/customers"]` | 0 | 4 con `analytical_routes_enabled = true` |

Con la API apagada se esperan cero recursos del módulo. Al habilitar solo
salud se esperan cinco adiciones de Terraform. La ruta, su método y su
integración se importan dentro de la REST API y forman parte de esos cinco.
Con logs serían seis. Con analítica serían nueve, o diez con logs. Si el
estado coincide con los 49 recursos reportados, la primera activación
dejaría 54 administrados. El stage mantiene caché, X-Ray, métricas detalladas
y logs de ejecución deshabilitados. El alcance excluye dominios
personalizados, WAF, usage plans y API keys.

### Publicación y política Lambda

OpenAPI define la lista completa de rutas. La importación `overwrite`
elimina métodos y rutas retirados antes de tomar la siguiente instantánea.
El deployment usa el SHA-256 del JSON, incluido el URI de integración. El
stage se mueve a la nueva instantánea antes de retirar la anterior gracias a
`create_before_destroy`. Los ajustes y logs del stage se administran fuera del
contrato de rutas. Una actualización manual de rutas puede quedar fuera de
la detección de drift del documento importado. Mantener las rutas en
Terraform y validar el stage publicado con una exportación de API Gateway.
[Importación OpenAPI de AWS](https://docs.aws.amazon.com/apigateway/latest/developerguide/api-gateway-import-api-update.html)

Cada ruta publicada tiene su propia declaración `Allow` en la función
existente. Para salud, el principal es `apigateway.amazonaws.com`, la acción es
`lambda:InvokeFunction` y el ARN de origen tiene esta forma literal, con los
valores reales de la cuenta y la API en el despliegue.

```text
arn:aws:execute-api:us-east-2:<cuenta>:<api-id>/dev/GET/health
```

El permiso se concede después de configurar throttling. Durante la creación,
el stage puede existir brevemente antes de que la invocación esté disponible.
El ámbito excluye `test-invoke-stage`, así que la verificación se hace por la
URL HTTPS publicada. Las declaraciones por endpoint permiten revocar un
recurso específico y facilitan comprobar el alcance del permiso. La
autorización del llamador para analítica se controla además con IAM SigV4.
[Formato de ARN de API Gateway](https://docs.aws.amazon.com/apigateway/latest/developerguide/api-gateway-control-access-using-iam-policies-to-invoke-api.html)
· [Autorización SigV4 en OpenAPI](https://docs.aws.amazon.com/apigateway/latest/developerguide/api-gateway-swagger-extensions-authtype.html)

### Observabilidad

`access_logs_enabled` empieza en `false`. Al habilitarlo se crea
`/aws/apigateway/ceiba-retail-lakehouse-dev-rest-api/dev/access` con 14 días de
retención y un JSON por petición. Sus campos son ID extendido generado por
API Gateway, método, plantilla de ruta, código HTTP, latencia en milisegundos
y estado de integración de Lambda cuando exista. La plantilla de ruta evita
registrar valores de la URL. El formato omite cuerpos, consultas, filtros,
credenciales, tokens, IP y cabeceras. El tracing de datos sigue deshabilitado.
[Variables de access logs](https://docs.aws.amazon.com/apigateway/latest/developerguide/api-gateway-variables-for-access-logging.html)

Antes de activar los logs, una revisión de cuenta autorizada debe confirmar
el `cloudwatchRoleArn` de API Gateway en `us-east-2`, que STS esté activo, que
el rol confíe en `apigateway.amazonaws.com` y que permita entregar los logs a
CloudWatch. Consultar el ARN con
`aws apigateway get-account --region us-east-2 --query cloudwatchRoleArn --output text`.
El rol regional es compartido por las REST APIs de la cuenta.
`aws_api_gateway_account` administra ese ajuste regional y queda fuera del
módulo. Si falta el rol o sus permisos, mantener los logs apagados y tramitar
la aprobación del cambio regional por separado. Tras una activación
autorizada, confirmar la entrega de una entrada con el ID extendido de la
prueba HTTPS y comprobar que solo tenga los seis campos.
[Requisitos de AWS para CloudWatch](https://docs.aws.amazon.com/apigateway/latest/developerguide/set-up-logging.html)
· [Recurso regional del proveedor Terraform](https://registry.terraform.io/providers/hashicorp/aws/latest/docs/resources/api_gateway_account.html)

### Frontend y CORS

El checkout de infraestructura contiene el dashboard con datos simulados.
La referencia local `origin/feat/advanced-dashboard` muestra que el navegador
llama rutas `/api/sales/*` del mismo origen y Next.js consulta el backend
desde sus Route Handlers con `RETAIL_API_URL`. Ese flujo prescinde de CORS.
Los handlers construyen la URL con una ruta absoluta, por lo que la
resolución de `new URL("/sales/...", baseUrl)` quitaría `/dev`. La futura
integración requiere coordinar con Juan cómo conservar el prefijo y firmar
las solicitudes hacia AWS desde el servidor.

Si se aprueba acceso directo desde el navegador, definir una lista explícita
de orígenes aprobados por ambiente y el preflight `OPTIONS` de cada método
expuesto. En integración proxy, Lambda debe devolver los headers CORS
correctos en sus respuestas de éxito y error. API Gateway necesita
configuración propia para rechazos generados antes de invocar Lambda. El
módulo inicial no define preflight ni políticas CORS.
[CORS para REST APIs de AWS](https://docs.aws.amazon.com/apigateway/latest/developerguide/how-to-cors.html)

## Procedimiento operativo sujeto a aprobación

### Activar y revisar el plan

1. Desde `infrastructure/`, comprobar que los valores operativos vigentes
   mantienen Lambda habilitada con el ZIP aprobado, Bronze incremental
   habilitado, diagnóstico EMRFS en `capture`, y Silver y Gold deshabilitados.
   Usar el estado y la cuenta de `dev` en `us-east-2`.
2. Crear el archivo local ignorado `backend-rest-api.tfvars` con lo siguiente.

   ```hcl
   backend_rest_api = {
     enabled                   = true
     analytical_routes_enabled = false
     access_logs_enabled       = false
   }
   ```

3. Para un plan real autorizado, inicializar los módulos locales y guardar
   el plan con permisos de archivo restrictivos. Los comandos conservan los
   valores operativos que ya carga Terraform. Mantener privados el plan y el
   estado.

   ```bash
   umask 077
   terraform init -input=false -lockfile=readonly
   terraform plan -input=false -var-file=backend-rest-api.tfvars -out=backend-rest-api.tfplan
   terraform show backend-rest-api.tfplan
   ```

4. Esperar 5 adiciones, 0 cambios y 0 eliminaciones de recursos si el estado
   coincide con la configuración previa. Comprobar el permiso de `/health`,
   la ausencia de rutas analíticas y logs de acceso, y los ajustes del stage.
   Detenerse ante diferencias fuera del módulo, incluida cualquier
   modificación de Lambda, de Bronze o del diagnóstico EMRFS.
5. Con el plan exacto aprobado para despliegue, ejecutar
   `terraform apply -input=false backend-rest-api.tfplan`. Si cambia la
   configuración o el estado, generar y revisar un plan nuevo.

### Validar HTTPS e integración

Ejecutar estas verificaciones después de un despliegue autorizado, desde
`infrastructure/`. Requieren los outputs reales.

```bash
api_outputs="$(terraform output -json backend_rest_api)"
read_output() {
  python3 -c 'import json, sys; print(json.load(sys.stdin)[sys.argv[1]])' "$1" <<< "$api_outputs"
}
health_url="$(read_output health_url)"
base_url="$(read_output base_url)"

health_response="$(curl --silent --show-error --fail --proto '=https' --max-time 30 \
  --write-out '\n%{http_code}' "$health_url")" || exit 1
python3 -c '
import json, sys
body, code = sys.stdin.read().rstrip().rsplit("\n", 1)
data = json.loads(body)
valid = (
    code == "200"
    and set(data) == {"service", "status", "version"}
    and data["status"] == "ok"
    and data["service"] == "ceiba-retail-api"
    and isinstance(data["version"], str)
    and bool(data["version"])
)
sys.exit(0 if valid else 1)
' <<< "$health_response" || exit 1

for path in /sales/summary /sales/temporal /sales/geography /sales/customers /unknown; do
  status="$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' \
    --proto '=https' --max-time 30 "$base_url$path")"
  case "$status" in 403|404) ;; *) exit 1 ;; esac
done

status="$(curl --silent --show-error --output /dev/null --write-out '%{http_code}' \
  --proto '=https' --max-time 30 --request POST "$health_url")"
case "$status" in 403|404) ;; *) exit 1 ;; esac
```

En una inspección AWS autorizada, exportar el stage con `get-export` y
confirmar que `paths` contiene exclusivamente `/health` con método GET.
Revisar el ARN de integración y los ajustes efectivos del stage. Inspeccionar
la política Lambda con `get-policy` y confirmar la única declaración de este
API ID, con el origen exacto y principal descritos arriba. Un código 403 o
404 por sí solo no prueba que el método esté ausente del contrato.

```bash
api_id="$(read_output api_id)"
aws apigateway get-export --region us-east-2 --rest-api-id "$api_id" \
  --stage-name dev --export-type oas30 --parameters extensions=integrations \
  backend-rest-api-dev-export.json
aws apigateway get-stage --region us-east-2 --rest-api-id "$api_id" --stage-name dev
aws lambda get-policy --region us-east-2 --function-name ceiba-retail-lakehouse-dev-api
```

Revisar la salida localmente y redactar identificadores antes de compartir
evidencia. Si salud devuelve 5xx, comprobar el ARN y el permiso exacto,
después revisar los logs vigentes de Lambda. Para validar throttling en una
ventana autorizada, observar códigos 429 y métricas básicas durante una ráfaga
breve. Evitar pruebas de carga sostenida en la cuenta del proyecto.

### Analítica y retiro

- Activar `analytical_routes_enabled = true` solo tras aprobación
  independiente de los cuatro endpoints. Validar filtros, columnas,
  agregación y privacidad, en especial `/sales/customers`. Verificar permisos
  efectivos de solo lectura de `ceiba_api` sobre los objetos SQL aprobados.
  Definir la identidad del servidor Next.js con `execute-api:Invoke`
  limitado a los ARN de esos cuatro GET y firmar las solicitudes con SigV4.
  Revisar el plan del nuevo deployment y las cuatro declaraciones exactas.
  Probar por HTTPS que un cliente sin firma o sin permiso recibe 403 y que
  el cliente autorizado recibe la respuesta aprobada con datos de prueba.
- Para volver a salud, desactivar analítica y revisar un plan de reemplazo de
  deployment y revocación de los cuatro permisos. Repetir las pruebas de
  rutas ausentes después del despliegue autorizado.
- Para retirar API Gateway, usar `backend_rest_api = {}` en el tfvars local
  y revisar un plan de eliminación limitado a las direcciones del módulo.
  Si los logs están activos, el plan también elimina el grupo dedicado y sus
  entradas. Resolver su conservación antes del retiro si hace falta
  evidencia. Aplicar el plan autorizado y verificar que el output quede
  nulo y que la política Lambda ya no contenga permisos de ese API ID.

## Verificación local y costo

Las pruebas `infrastructure/tests/backend-rest-api-*.tftest.hcl` usan
`mock_provider` y `command = plan`. Cubren el opt-in, las dependencias,
el contrato OpenAPI, la política, el deployment, el stage y los logs.
Ejecutar `terraform test` en una copia de configuración sin los tfvars
operativos ignorados para que las pruebas de valores por defecto vean los
defaults. Conservar el tfvars de Bronze versionado, el lockfile y el artefacto
aprobado en su ruta relativa para las pruebas del stack raíz.

La suite aislada ejecutada para este checkpoint pasó 15 casos Terraform,
incluidos 7 de API Gateway. La comparación de los planes simulados arrojó
cinco adiciones y la misma configuración para los 49 recursos previos,
excluidos los valores generados al azar por el proveedor simulado. Ruff,
Terraform fmt, Terraform validate y las verificaciones de espacios en Git
pasaron. Pytest reportó 357 pruebas aprobadas y 3 módulos Spark omitidos
porque requieren el contenedor Glue. El proveedor emitió la advertencia
preexistente de deprecación de `expected_bucket_owner` en el diagnóstico.

Estimación incremental por tráfico, antes de créditos, transferencia y
logs. Supone una invocación x86_64 de 256 MiB por llamada y 100 ms
facturados por invocación como escenario ilustrativo.

| Llamadas al mes | REST API | Lambda solicitudes + cómputo | Total aprox. |
| ---: | ---: | ---: | ---: |
| 10.000 | USD 0,035 | USD 0,006 | USD 0,041 |
| 1.000.000 | USD 3,50 | USD 0,62 | USD 4,12 |
| 5.184.000 (2/s durante 30 días) | USD 18,14 | USD 3,20 | USD 21,34 |

Los access logs opcionales añaden ingestión, almacenamiento y consultas.
Con 300 bytes por entrada, un millón de llamadas equivale aproximadamente a
0,3 GB y USD 0,15 de ingestión si se usa una referencia de USD 0,50/GB. Los
logs de Lambda y la transferencia se facturan según volumen y tarifas
aplicables. Throttling de 2 solicitudes/s con ráfaga 5 es de mejor esfuerzo.
La ráfaga limita admisiones, mientras que la concurrencia depende también
de la duración de Lambda. El gasto total puede superar los USD 20 y la API
comparte la concurrencia regional reportada de 10.
[Precios de API Gateway en Ohio](https://aws.amazon.com/api-gateway/pricing/)
· [Precios de Lambda](https://aws.amazon.com/lambda/pricing/)
· [Precios de CloudWatch](https://aws.amazon.com/cloudwatch/pricing/)
· [Throttling de API Gateway](https://docs.aws.amazon.com/apigateway/latest/developerguide/api-gateway-request-throttling.html)
