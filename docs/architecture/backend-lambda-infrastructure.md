# Backend Lambda — checkpoint 169.3.1

Terraform incorpora un módulo opcional para invocación directa mediante IAM en
`us-east-2`. Con la configuración predeterminada hay cero instancias del módulo,
no se leen archivos del paquete y `backend_lambda` es `null`. Terraform
normalmente omite los outputs nulos de `terraform output` y del state. Al
activarlo, el objeto incluye `function_name`, `function_arn`, `invoke_arn`,
`role_name`, `log_group_name` y `artifact_sha256`.

## Recursos y contrato

| Dirección relativa a `module.backend_lambda[0]` | Configuración |
| --- | --- |
| `aws_lambda_function.api` | `<name_prefix>-api`, ZIP local, `python3.11`, `x86_64`, `backend.handler.lambda_handler`, 256 MB, 25 s |
| `aws_iam_role.api` | `<name_prefix>-api-role`, confianza exclusiva en `lambda.amazonaws.com` para `sts:AssumeRole` |
| `aws_iam_role_policy.api` | `<name_prefix>-api-execution`, política inline con permisos de ejecución |
| `aws_cloudwatch_log_group.api` | `/aws/lambda/<name_prefix>-api`, retención de 14 días |

El entorno contiene el ARN completo del secreto Neon DW API existente en
`NEON_API_SECRET_ID` y `/var/task/botocore/cacert.pem` en `NEON_CA_PATH`.
Lambda asigna `AWS_REGION`. Terraform usa el ARN administrado por el módulo
de seguridad y nunca recupera el valor del secreto. La función usa la red
administrada por Lambda para llegar a Secrets Manager y al endpoint TLS de
Neon. No se agregan VPC, API Gateway, Function URL, permisos públicos,
disparadores, capas, buckets ni concurrencia aprovisionada.

Desde la raíz Terraform `infrastructure`, el módulo resuelve la ruta absoluta
de `../dist/lambda-8429940/backend-lambda.zip` y el `manifest.json` adyacente.
La revisión aprobada es `8429940cad9f247421165e920092498ba857712a`. Terraform
comprueba la existencia del ZIP, su tamaño real de 21 992 865 bytes y su
SHA-256 `80dabc5b8206143d5f525bbf4bb5779042bcc28c41990f5c01e006b4c66613be`.
El hash identifica los bytes del ZIP ya revisado, cuyo tamaño extraído se
verificó en 35 870 958 bytes. Terraform contrasta el tamaño extraído declarado
y los campos de revisión, runtime, arquitectura, handler, CA y ZIP con el
manifiesto. El `source_code_hash` es el SHA-256 de los bytes del ZIP en Base64.
Los límites directos que se verifican son 50 MiB comprimidos y 250 MiB
extraídos. Un cambio de candidato requiere revisar y actualizar los valores
fijados en Terraform. [Cuotas de AWS Lambda](https://docs.aws.amazon.com/lambda/latest/dg/gettingstarted-limits.html)

## IAM y registros

La política de ejecución contiene dos permisos `Allow`.

| Acciones | Recurso | Condiciones |
| --- | --- | --- |
| `secretsmanager:GetSecretValue` | ARN completo de `module.security.neon_dw_api_secret_arn` | `StringEqualsIfExists` exige `AWSCURRENT` si se especifica `secretsmanager:VersionStage`. `Null` exige que `secretsmanager:VersionId` esté ausente. |
| `logs:CreateLogStream`, `logs:PutLogEvents` | `arn:aws:logs:us-east-2:<cuenta>:log-group:/aws/lambda/<name_prefix>-api:log-stream:*` | El comodín cubre únicamente los streams de ese grupo. |

El candidato llama a Secrets Manager con `SecretId` solamente. Cuando se
omiten ambos selectores, Secrets Manager devuelve `AWSCURRENT`. La condición
sobre `VersionId` cierra la vía de solicitar otra versión por su identificador
sin indicar `VersionStage`. La política deja implícitamente denegadas las
lecturas del secreto OLTP, del ETL y de cualquier otro secreto, así como el
acceso a S3, Glue, DynamoDB, administración IAM y borrado. Está previsto el
cifrado del secreto con `aws/secretsmanager`. Una clave administrada por el
cliente exigiría revisar el diseño y sus permisos KMS. [GetSecretValue](https://docs.aws.amazon.com/secretsmanager/latest/apireference/API_GetSecretValue.html) · [Operadores de IAM](https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_policies_elements_condition_operators.html)

Terraform crea el grupo antes de la función, por lo que el rol de ejecución
carece de `logs:CreateLogGroup`. Lambda usa su grupo predeterminado. El
candidato registra la clase de excepción de una consulta fallida. Durante
las pruebas se conserva solo evidencia operativa depurada, sin eventos HTTP
completos, credenciales, contenido del secreto ni datos de clientes.
[Permisos sobre streams de CloudWatch Logs](https://docs.aws.amazon.com/AmazonCloudWatch/latest/logs/iam-identity-based-access-control-cwl.html)

## Validación local

Las pruebas nativas usan `mock_provider "aws"` y ejecutan solo planes. La
prueba de apagado verifica Bronze histórico e incremental, Silver y Gold
deshabilitados, y EMRFS en `capture` con logging S3 y sin piloto Glue. Puede
ejecutarse en una copia de `infrastructure` que conserve
`bronze-incremental.auto.tfvars` y carezca del directorio `dist` adyacente.
La prueba del artefacto usa el candidato aprobado y cubre configuración,
política, reserva opcional y rechazo por falta de ZIP, tamaño, hash o
manifiesto inconsistente. Pytest comprueba el conjunto de recursos y que el
root pasa solo el ARN del secreto API.

```bash
terraform -chdir=infrastructure validate
terraform -chdir=infrastructure test -filter=tests/backend-lambda-default.tftest.hcl
terraform -chdir=infrastructure test -filter=tests/backend-lambda-artifact.tftest.hcl
```

El checkpoint pasó 8 planes de prueba. La comparación mostró 45 recursos
administrados con Lambda apagada y 49 con Lambda activa. Los 51 registros
comunes del plan simulado, incluidos los seis data sources cuya lectura se
planificó, coincidieron campo por campo. Ruff, formato Ruff, Pytest
(357 aprobadas, 3 módulos Spark omitidos), Terraform fmt, Terraform validate
y las comprobaciones de espacios de Git aprobaron. El proveedor emitió una
advertencia preexistente sobre `expected_bucket_owner` en EMRFS.

## Activación futura autorizada

Los comandos AWS y los planes reales de esta sección corresponden a una
ventana futura autorizada. Usar la cuenta académica y la configuración
operativa existente de Terraform, que mantiene Bronze activo y EMRFS en
`capture`. Confirmar saldo disponible dentro del presupuesto de USD 20.

### Cuota regional

```bash
aws lambda get-account-settings --region us-east-2 \
  --query '{TotalConcurrency:AccountLimit.ConcurrentExecutions,UnreservedConcurrency:AccountLimit.UnreservedConcurrentExecutions,CodeLimit:AccountLimit.TotalCodeSize,CodeUsed:AccountUsage.TotalCodeSize}'
```

La función usa la capacidad compartida por defecto. Una reserva de 2 limita
las ejecuciones simultáneas de esta función y reduce la capacidad compartida
por los demás consumidores. Para una reserva nueva de 2, debe haber al menos
102 unidades sin reservar justo antes del despliegue. AWS conserva 100 para
las funciones sin reserva. Con cuota insuficiente, un dato faltante o una
restricción de cuenta, mantener `reserve_concurrency = false` y probar una
invocación directa a la vez. Confirmar además el espacio disponible para el
paquete en la cuota regional de código. [Concurrencia reservada de Lambda](https://docs.aws.amazon.com/lambda/latest/dg/configuration-concurrency.html) · [Configuración de cuenta](https://docs.aws.amazon.com/cli/latest/reference/lambda/get-account-settings.html)

### Plan y despliegue

1. Desde la raíz del repositorio, verificar que el ZIP y el manifiesto sean
   los aprobados. Mantenerlos en la misma ruta y con los mismos bytes entre
   plan y apply. Restringir el acceso de escritura a esos archivos durante
   la ventana operativa. Revalidar el hash antes de apply.
2. Guardar `infrastructure/backend-lambda.local.tfvars` como configuración
   local ignorada por Git. Usar el valor `true` de `reserve_concurrency`
   solo después de verificar la cuota.

   ```hcl
   backend_lambda = {
     enabled             = true
     reserve_concurrency = false
   }
   ```

3. Inicializar con `terraform -chdir=infrastructure init -lockfile=readonly`
   usando el backend habitual. Crear y revisar un plan con permisos de archivo
   restrictivos. Usar las variables operativas existentes para los demás
   componentes.

   ```bash
   umask 077
   terraform -chdir=infrastructure plan \
     -var-file=backend-lambda.local.tfvars -out=backend-lambda.tfplan
   terraform -chdir=infrastructure show -json backend-lambda.tfplan | jq -r '
     .resource_changes[] | select(.mode == "managed" and .change.actions != ["no-op"]) |
     [.address, (.change.actions | join(","))] | @tsv'
   ```

4. Partiendo de 45 recursos reportados y sin drift, esperar cuatro altas en
   `module.backend_lambda[0]`, cero cambios, cero bajas y 49 recursos totales.
   Los nueve data sources existentes se conservan. Detenerse si hay otra
   acción sobre recursos administrados o el plan revela un conflicto con un
   nombre existente. Con aprobación explícita, revalidar el SHA-256 y ejecutar
   `terraform -chdir=infrastructure apply backend-lambda.tfplan` usando el
   plan revisado. La identidad de despliegue necesita `iam:PassRole` para el
   rol nuevo. El rol de ejecución tiene su propio conjunto de permisos.

### Código desplegado e invocación directa

```bash
set -euo pipefail
umask 077
test_dir=$(mktemp -d)
printf '%s\n' '80dabc5b8206143d5f525bbf4bb5779042bcc28c41990f5c01e006b4c66613be  dist/lambda-8429940/backend-lambda.zip' | sha256sum -c -
function_name=$(terraform -chdir=infrastructure output -json backend_lambda | jq -er .function_name)
expected=$(openssl dgst -sha256 -binary dist/lambda-8429940/backend-lambda.zip | openssl base64 -A)
actual=$(aws lambda get-function-configuration --region us-east-2 \
  --function-name "$function_name" --query 'CodeSha256' --output text)
test "$expected" = "$actual"
printf '%s\n' '{"httpMethod":"GET","path":"/health"}' > "$test_dir/health-event.json"
aws lambda invoke --region us-east-2 --function-name "$function_name" \
  --invocation-type RequestResponse --cli-binary-format raw-in-base64-out \
  --payload "fileb://$test_dir/health-event.json" "$test_dir/health-response.json" \
  > "$test_dir/health-invoke.json"
jq -e '.StatusCode == 200 and (.FunctionError == null)' "$test_dir/health-invoke.json"
jq -e '.statusCode == 200 and (.body | fromjson | .status == "ok")' "$test_dir/health-response.json"
```

Invocar con una identidad autorizada para `lambda:InvokeFunction` sobre el
ARN exacto. Confirmar también que la función está `Active`, que la última
actualización terminó con éxito y que el grupo previsto recibe registros.
Si se activó la reserva, confirmar `ReservedConcurrentExecutions = 2`.
Un 200 de `/health` verifica la carga del paquete y la ejecución del handler.
Esa ruta no abre una conexión a Neon. [Invocación directa con AWS CLI](https://docs.aws.amazon.com/cli/latest/reference/lambda/invoke.html)

### TLS, Secrets Manager y PostgreSQL

1. Revisar en IAM la política efectiva y el cifrado del secreto mediante
   metadatos. En una ventana autorizada, verificar con IAM o CloudTrail los
   resultados de autorización esperados para el ARN API y los rechazos
   fuera del alcance. Conservar solo metadatos depurados. La simulación es
   evidencia previa a la prueba del runtime.
2. Coordinar con Juan la evidencia de migraciones aplicadas, la política
   financiera vigente para ventas y la verificación de privilegios efectivos
   de `ceiba_api`. Verificar `USAGE` en `dw`, acceso a las funciones o vistas
   aprobadas y ausencia de privilegios de escritura o acceso a datos fuera de
   ese contrato. Comprobar también los privilegios predeterminados.
3. Con esos requisitos cerrados, invocar `GET /sales/summary` con un rango
   acotado de datos de prueba aprobados y revisar solo el estado, el esquema
   y los agregados esperados. El handler usa `ceiba_api` en `ceiba_dw`, CA
   del paquete, `sslmode=verify-full`, `channel_binding=require` y una
   transacción de solo lectura. Un resultado exitoso con el hash de código
   verificado prueba esa ruta de acceso desde Lambda. Correlacionar la llamada
   con el éxito de `GetSecretValue` del rol en CloudTrail y con la sesión
   `ceiba-retail-api` mediante metadatos de Neon, si están disponibles. Ante
   un fallo, revisar la clase de error y la evidencia de IAM y Neon, sin
   registrar cuerpos completos ni relajar TLS. La validación cubre TLS del
   cliente hasta el endpoint de Neon. [Contrato de seguridad Neon DW](neon-dw-security.md)

   Reutilizar `function_name` y `test_dir` del paso anterior y definir
   `CEIBA_TEST_START_DATE` y `CEIBA_TEST_END_DATE` con las fechas de prueba
   aprobadas en formato `YYYY-MM-DD`.

   ```bash
   jq -n --arg start "${CEIBA_TEST_START_DATE:?}" --arg end "${CEIBA_TEST_END_DATE:?}" '
     {httpMethod:"GET", path:"/sales/summary", queryStringParameters:{startDate:$start, endDate:$end}}' \
     > "$test_dir/summary-event.json"
   aws lambda invoke --region us-east-2 --function-name "$function_name" \
     --invocation-type RequestResponse --cli-binary-format raw-in-base64-out \
     --payload "fileb://$test_dir/summary-event.json" "$test_dir/summary-response.json" \
     > "$test_dir/summary-invoke.json"
   jq -e '.StatusCode == 200 and (.FunctionError == null)' "$test_dir/summary-invoke.json"
   jq -e '.statusCode == 200 and (.body | fromjson | keys == ["averageTicket", "customerCount", "invoiceCount", "totalSales"])' \
     "$test_dir/summary-response.json"
   ```

### Retiro

Poner `backend_lambda = { enabled = false }` en el archivo local y guardar un
plan nuevo con los mismos parámetros. Esperar cuatro bajas, todas bajo
`module.backend_lambda[0]`, y ningún cambio en la infraestructura previa.
El retiro también elimina el grupo y sus registros. Preservar antes la
evidencia operativa autorizada y depurada. Aplicar el plan de retiro solo con
aprobación explícita. Verificar que la función, la política, el rol y el
grupo se hayan retirado. Conservar el secreto de Neon administrado por el
módulo de seguridad.

## Costo mensual incremental

La configuración apagada agrega USD 0. La función activa usa facturación
por solicitud y duración. La reserva opcional de 2 no tiene un cargo propio.
Para 1 000 invocaciones de 1 s a 256 MB, 1 000 lecturas del secreto existente
y 10 MB de logs, el orden de magnitud es USD 0,015 al mes sin capa gratuita.
El cálculo usa USD 0,0042 de cómputo, USD 0,0002 de solicitudes, USD 0,005
de Secrets Manager y USD 0,005 de ingesta, más almacenamiento de logs de
menos de USD 0,001 bajo ese volumen. Si las 1 000 invocaciones alcanzan los
25 s, el mismo escenario ronda USD 0,12. Son estimaciones incrementales.
El acumulado de la cuenta, transferencia, consultas de logs, consumo de Neon
y uso real se verifican por separado antes de autorizar. [Lambda](https://aws.amazon.com/lambda/pricing/) · [CloudWatch Logs](https://aws.amazon.com/blogs/compute/aws-lambda-introduces-tiered-pricing-for-amazon-cloudwatch-logs-and-additional-logging-destinations/) · [Secrets Manager](https://aws.amazon.com/secrets-manager/pricing/)

## Verificaciones pendientes en el entorno administrado

Confirmar drift, cuota y uso de cuenta, IAM efectivo al omitir `VersionStage`
y `VersionId`, entrega de logs, carga del ZIP en Amazon Linux 2 y la ruta de
conexión a Neon. AWS publica el 30 de junio de 2027 como fecha de retiro de
soporte de `python3.11`; verificar la vigencia de ese calendario de cara a
otra ventana. [Calendario de runtimes de Lambda](https://docs.aws.amazon.com/lambda/latest/dg/lambda-runtimes.html)
