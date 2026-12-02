# Diagnóstico EMRFS mediante S3 Server Access Logging

Checkpoint 168-C.7.D14. Implementación local para revisión independiente.

## Arquitectura y alcance

El piloto usa un bucket de origen sintético y un bucket separado de registros,
ambos en la misma cuenta y en `us-east-2`. Solo el origen sintético tiene
Server Access Logging. El Lakehouse productivo queda fuera de la captura y del
alcance del rol diagnóstico.

Glue 5.0 genera 32 filas sintéticas en cuatro particiones, crea un UUID v4
hexadecimal por ejecución y llama a
`data.write.mode("errorifexists").parquet(uri)`. El origen tiene versionado
para reproducir esa característica del Lakehouse. Las rutas conservan el
sufijo del writer y su barra final.

```text
artifacts/diagnostics/emrfs/bronze/incremental/lote=01/runs/<uuid>/fuente=cliente/
```

Los segmentos de tabla, corrida y lote tienen el mismo orden que en Bronze.
El ancla agrega tres niveles. Una denegación en uno de esos niveles indica
un sondeo en el entorno de diagnóstico y requiere distinguirlo de los padres
que sí existen en Bronze. El bucket, el rol y su contexto de autorización son
sintéticos. El piloto aísla la escritura Spark y sus sondeos de existencia y
commit. La ingesta, el preflight del writer, DynamoDB y la publicación quedan
fuera de la prueba.

El script registra las fases de ejecución y una lista fija de propiedades de
Spark, Hadoop, FileSystem y committers. La configuración de Hadoop se
distingue de los valores que resuelven las clases cargadas. Si la excepción
S3 ofrece un Request ID reconocible, el script lo registra en
`diagnostic_failed.s3_request_id`. El formato de error puede variar con el
runtime. El handler Java y su Log4j2 se conservan como experimento suspendido.
Glue recibe únicamente el script Python y usa su configuración administrada
de logging. [Runtime de Glue 5.0](https://docs.aws.amazon.com/glue/latest/dg/migrating-version-50.html)

## Fases, permisos y costo

| `emrfs_diagnostic.phase` | Recursos diagnósticos previstos | Uso |
|---|---:|---|
| `off` | 0 | Valor por defecto. |
| `capture` | 12 | Dos buckets y sus controles, versionado del origen, política y lifecycle del destino, logging del origen. |
| `pilot` | 17 | Conserva la captura y agrega un job Glue 5.0, un rol, su política y dos grupos de CloudWatch Logs. |
| `drain` | 11 | Retira el job y la configuración de logging. Mantiene ambos buckets y las condiciones de entrega para registros rezagados. |
| `retain-source` | 5 | Mantiene el origen versionado y sus objetos sintéticos. Retira el destino de logs una vez vacío. |

Ambos buckets tienen bloqueo de acceso público, SSE-S3 y
`BucketOwnerEnforced`. Los nombres determinísticos incorporan la cuenta y
una huella del proyecto y entorno. El destino concede solo
`s3:PutObject` a `logging.s3.amazonaws.com` en `server-access/*`, condicionado
al ARN exacto del origen y a la cuenta. El destino queda sin versionado y la
regla de lifecycle vence los registros a los tres días. El vencimiento lógico
y la eliminación efectiva pueden tener tiempos distintos. Ambos buckets
tienen `force_destroy = false`. [Permisos de entrega](https://docs.aws.amazon.com/AmazonS3/latest/userguide/enable-server-access-logging.html) · [Consideraciones de expiración](https://docs.aws.amazon.com/AmazonS3/latest/userguide/lifecycle-expire-general-considerations.html)

El rol Glue solo accede al origen diagnóstico y a sus dos grupos CloudWatch.
Conserva las condiciones de prefijo de Bronze bajo el ancla sintética. La
lectura de artefactos se limita a la clave exacta de la revisión y los
permisos de salida se limitan a tabla y temporal. La política carece de
listado general y de acciones de borrado. La lectura de los logs S3
corresponde al operador autorizado, mediante permisos sobre el prefijo
`server-access/` del destino.

Los registros se entregan a S3 sin cargo de entrega. Se facturan el
almacenamiento, las consultas y descargas según uso y los cargos aplicables
por solicitudes S3. El piloto conserva dos workers G.1X, cinco minutos,
concurrencia uno y cero reintentos. A USD 0,44 por DPU-hora, cinco minutos
representan aproximadamente USD 0,073 de Glue. CloudWatch tiene retención
de tres días y su costo depende del volumen. [Entrega de logs](https://docs.aws.amazon.com/AmazonS3/latest/userguide/ServerLogs.html) · [Precios S3](https://aws.amazon.com/s3/pricing/) · [Precios Glue](https://aws.amazon.com/glue/pricing/) · [Precios CloudWatch](https://aws.amazon.com/cloudwatch/pricing/)

## Candidato IAM para los sondeos de ancestros (168-C.7.D16.4)

Según la evidencia del piloto, el committer optimizado EMRFS escribió cuatro
Parquet y falló durante `commitJob`. El S3 Server Access Log del Request ID
`7ADPJK5D66N887AD` registró `ListObjectsV2`, HTTP 403 `AccessDenied`,
`Prefix=artifacts/`, `Delimiter=/` y `MaxKeys=1`. Solo se ha observado el
sondeo de `artifacts/`. Los demás prefijos son candidatos derivados de la
jerarquía diagnóstica de salida del lote 01.

La corrección conserva `ListDiagnosticOutputAndTemporaryPrefixes` y añade
dos declaraciones que conceden exclusivamente `s3:ListBucket` sobre el ARN
exacto del bucket diagnóstico de origen. Ambas exigen simultáneamente
`StringEquals` para `s3:delimiter = /` y `NumericEquals` para
`s3:max-keys = 1`.

- `ProbeDiagnosticOutputAncestors` usa `StringEquals` para estos siete prefijos.

  ```text
  artifacts/
  artifacts/diagnostics/
  artifacts/diagnostics/emrfs/
  artifacts/diagnostics/emrfs/bronze/
  artifacts/diagnostics/emrfs/bronze/incremental/
  artifacts/diagnostics/emrfs/bronze/incremental/lote=01/
  artifacts/diagnostics/emrfs/bronze/incremental/lote=01/runs/
  ```

- `ProbeDiagnosticOutputRunAncestor` usa `StringLike` únicamente para
  `artifacts/diagnostics/emrfs/bronze/incremental/lote=01/runs/????????????????????????????????/`.
  Cada `?` coincide con un carácter. IAM no garantiza que esos 32 caracteres
  sean hexadecimales ni que excluyan barras. El script genera el UUID
  hexadecimal de la ejecución.

Las declaraciones excluyen el prefijo vacío y el listado global, y mantienen
el alcance de objetos y del bucket de logs. `MaxKeys=1` limita los resultados
por solicitud. Las solicitudes paginadas pueden enumerar más resultados en
un prefijo permitido. [Operadores IAM](https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_policies_elements_condition_operators.html) · [Paginación de ListObjectsV2](https://docs.aws.amazon.com/AmazonS3/latest/API/API_ListObjectsV2.html)

Con la fase `pilot` y sin deriva ni cambios ajenos, el plan futuro debe
mostrar `0 to add, 1 to change, 0 to destroy`, limitado a
`aws_iam_role_policy.emrfs_diagnostic[0]`. El incidente sigue abierto.
Una ejecución sintética posterior autorizada debe confirmar el resultado del
sondeo y la finalización de la escritura. Si vuelve a fallar, correlacionar
el nuevo Request ID con los parámetros de S3 antes de ampliar permisos.

## Comprobar la entrega antes de Glue

## Aplicación a Bronze incremental — checkpoint D17.2

El segundo piloto diagnóstico completó la escritura Parquet: cuatro archivos y
32 registros físicos verificados con PyArrow. La única falla de Glue fue
`SystemExit: 0` del entrypoint diagnóstico después de informar éxito; el job
Bronze productivo usa `main()` directamente. No se requiere otro piloto
sintético.

La política Bronze conserva sus permisos existentes y añade
`ProbeBronzeOutputAncestors` y `ProbeBronzeOutputRunAncestors`. Ambas limitan
`s3:ListBucket` al bucket Lakehouse y requieren simultáneamente delimiter `/`
y `max-keys = 1`. La primera autoriza los seis ancestros estáticos de los
lotes 01 y 02; la segunda solo el ancestro dinámico de corrida con 32
caracteres. No amplían acceso a lote 03 ni a otros prefijos. El cambio está
pendiente de revisión y plan Terraform; no se ejecutó AWS en este checkpoint.

Las operaciones de esta sección pertenecen a una fase posterior autorizada.
Josue revisa los planes, la evidencia y el costo de cada fase. Detener la
activación si el plan incluye cambios ajenos al diagnóstico.

1. Revisar un plan completo con `emrfs_diagnostic = { phase = "capture" }`.
   El plan debe crear únicamente los 12 recursos diagnósticos indicados.
   Tras una activación aprobada, confirmar que la configuración de logging
   apunta al destino correcto y al prefijo `server-access/`. Esa comprobación
   acredita la configuración. La entrega se confirma con el paso siguiente.
2. Desde una identidad operadora autorizada, emitir
   `ListObjectsV2` sobre el origen diagnóstico con
   `Prefix=artifacts/diagnostics/emrfs/probe/<uuid32>/`, `Delimiter=/` y
   `MaxKeys=1`. Es una lectura y no necesita crear objetos. Registrar la hora
   UTC, el prefijo y `ResponseMetadata.RequestId` del SDK. Consultar solo esos
   campos, sin depuración HTTP.
3. Cuando llegue un objeto bajo `server-access/`, copiarlo a un directorio
   local restringido y comprobar que el lector devuelve ese mismo Request ID,
   `ListObjectsV2`, HTTP 200 y los parámetros esperados. El log de una petición
   permitida demuestra la entrega de esa petición y no garantiza la cobertura
   del futuro 403. El servidor puede dejar fuera peticiones durante la
   propagación inicial, por lo que se puede repetir el sondeo con un UUID
   distinto tras comprobar la configuración y dentro de la ventana aprobada.
4. Cuando la entrega esté comprobada, publicar solo
   `emrfs_diagnostic.py` en
   `artifacts/diagnostics/emrfs/releases/<sha256>/emrfs_diagnostic.py` del origen
   sintético. Usar el SHA-256 del script como ID, evitar sobrescribir la clave y
   verificar su versión y hash. AWS recomienda esperar 15 minutos desde la
   activación inicial del versionado antes de escribir objetos. Revisar el plan
   con `phase = "pilot"` y `artifact_release = "<sha256>"`. El paso de
   `capture` a `pilot` agrega cinco recursos. Tras la aprobación, ejecutar una
   corrida sin argumentos adicionales y conservar su UUID, horario UTC, etapas
   y Request ID. [Propagación del versionado](https://docs.aws.amazon.com/AmazonS3/latest/userguide/versioning-workflows.html)

## Analizar registros y límites

El lector funciona sobre archivos de texto locales. La consulta por Request ID
es la más precisa.

```bash
uv run --locked --no-sync --offline --no-cache python -m \
  scripts.diagnostics.emrfs.read_s3_access_logs \
  --request-id ABCDEFGH12345678 /ruta/restringida/registro.log
```

Devuelve JSON por registro con Request ID, operación de listado o
`HeadBucket`, estado HTTP, código S3, `prefix`, `delimiter` y `max_keys`.
Los valores ausentes son `null` y los enviados vacíos se mantienen como
`""`. Se decodifican valores URL y se redactan prefijos fuera de la lista
sintética, valores inesperados y parámetros duplicados. El lector deja fuera
URI completas, usuarios, agentes, claves de objeto, cabeceras y datos de
autenticación. El código de salida es 1 sin coincidencias y 2 ante un error
de lectura. Sin Request ID se pueden buscar candidatos en una copia local
del intervalo de la corrida, con menor certeza para prefijos de raíz. Los
logs originales se tratan como material restringido. [Formato oficial de logs S3](https://docs.aws.amazon.com/AmazonS3/latest/userguide/LogFormat.html)

Un fallo del bootstrap de Glue puede ocurrir antes del primer evento del
script. En ese caso, la ventana de la corrida y los logs administrados
ayudan a buscar candidatos, pero identifican con menor certeza la llamada
que falló.

La entrega es de mejor esfuerzo y suele tardar horas. Puede incluir
duplicados, omitir peticiones y seguir tras deshabilitar la captura. S3
no entrega los registros normales de solicitudes bloqueadas por la
política de un endpoint VPC. La prueba caracteriza el entorno sintético.
Un `403` del piloto se considera explicado solo cuando se correlaciona
con la operación y sus parámetros en el log. [Cobertura y demora](https://docs.aws.amazon.com/AmazonS3/latest/userguide/ServerLogs.html) · [Límites de cobertura](https://docs.aws.amazon.com/AmazonS3/latest/userguide/logging-with-S3.html)

Si vence la ventana académica sin entrega, conservar la fase `capture` o
pasar a `drain` según el presupuesto y declarar la captura inconclusa.
Comprobar el destino, la política y la fuente. Si ya hay una corrida,
preservar el Request ID y los eventos de Glue. Los sondeos de lectura
autorizados contra prefijos sintéticos y las pruebas locales de la política
pueden acotar hipótesis mientras llega el registro. Esas comprobaciones
no identifican qué `prefix` y `delimiter` envió EMRFS en el fallo. El
procedimiento mantiene suspendido el handler Java y prescinde de CloudTrail.
[Diagnóstico de entrega de logs](https://docs.aws.amazon.com/AmazonS3/latest/userguide/troubleshooting-server-access-logging.html)

## Retiro controlado

1. Esperar a que Glue termine. Exportar la evidencia sanitizada de CloudWatch
   antes de que el plan retire sus grupos. Revisar y autorizar el paso a
   `drain`. Confirmar que el origen ya no envía nuevos registros y dar tiempo
   a entregas pendientes. La configuración deshabilitada puede tardar en
   propagarse.
2. Mantener los permisos y el lifecycle del destino durante el drenaje.
   Esperar a que expire y se elimine el contenido. Un vaciado manual, si
   se autoriza por separado, se limita al bucket de logs y a
   `server-access/`. Comprobar que no queden objetos, versiones o marcadores
   si se habilitó versionado fuera de Terraform, ni cargas multipart
   pendientes. Si reaparecen entregas, permanecer en `drain`.
3. Revisar y autorizar `retain-source` solo cuando el destino esté vacío.
   El plan retira el bucket de logs y sus controles. Esta fase conserva el
   script, sus versiones y los Parquet sintéticos en el origen. `off`
   solo procede con autorización separada y tras verificar que el
   origen versionado está vacío. No usar `force_destroy`.
