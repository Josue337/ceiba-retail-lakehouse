# Seguridad de Neon DW

Este documento registra el contrato de conexión y los resultados del paso
168.7.2. Los resultados de las conexiones y operaciones sobre Neon y AWS se
atribuyen al operador; no fueron repetidos durante esta actualización de
documentación. La evidencia estructurada está en
[`docs/evidence/neon-dw-security-validation.json`](../evidence/neon-dw-security-validation.json).

## Proyecto y roles de base de datos

El operador reportó el proyecto Neon `ceiba-retail-dw`, rama `production`,
base `ceiba_dw`, esquema `dw`, en Ohio. Versiones reportadas: PostgreSQL
18.7, psycopg 3.3.9 y libpq 18.6.

Los roles `ceiba_etl` y `ceiba_api` son independientes, no administrativos y
no tienen `CREATE` en `dw`. Los resultados reportados fueron:

| Rol | Operaciones permitidas | Operaciones denegadas |
|---|---|---|
| `ceiba_etl` | `INSERT`, `SELECT`, `UPDATE`, `DELETE` | `CREATE` en `dw` |
| `ceiba_api` | `SELECT` | `INSERT`, `UPDATE`, `DELETE`, `TRUNCATE`, `CREATE` en `dw` |

Antes de exponer la API, limitar `SELECT` de `ceiba_api` a vistas o tablas
analíticas autorizadas y revisar los default privileges. También están
pendientes el DDL dimensional y las migraciones, y la confirmación de
capacidad de almacenamiento de Neon antes de cargar las dimensiones.

## Secretos y consumidores

El operador reportó tres secretos: `neon-oltp`, `neon-dw` y `neon-dw-api`.
La política del Glue histórico está limitada al secreto OLTP. Los dos valores
de conexión DW se publicaron con boto3 fuera de Terraform; cada uno tiene una
versión `AWSCURRENT` y las contraseñas son independientes. Terraform gestiona
metadatos, no los valores de los secretos.

| Consumidor | Secreto previsto | Identidad de base | Estado de integración |
|---|---|---|---|
| Glue histórico / crawler Landing | `neon-oltp` | OLTP | Política histórica limitada al secreto OLTP, según configuración inspeccionada. |
| Glue Gold | `neon-dw` | `ceiba_etl` | Pruebas directas de rol reportadas; pruebas TLS, autorización efectiva y rol IAM del consumidor pendientes. |
| Lambda API | `neon-dw-api` | `ceiba_api` | Pruebas directas de rol reportadas; pruebas TLS, autorización efectiva y rol IAM del consumidor pendientes. |

La simulación IAM reportada usó el ARN exacto en cada evaluación: 6
evaluaciones, 2 `allowed`, 4 `implicitDeny`, 0 `explicitDeny` y 0 fallos.
Una simulación no equivale a una prueba real de autorización. Los futuros
consumidores necesitan roles IAM específicos, limitados al secreto
correspondiente; sus permisos efectivos deben verificarse en cada runtime.

## Contrato JSON de conexión

Ambos secretos siguen el mismo conjunto de campos. El valor de `username`
corresponde al consumidor. No se incluye una ruta de CA en el contrato:
durante la auditoría local se usó la CA del sistema
`/etc/ssl/certs/ca-certificates.crt`.

```json
{
  "host": "<endpoint DNS aprobado>",
  "port": 5432,
  "dbname": "ceiba_dw",
  "username": "<ceiba_etl o ceiba_api>",
  "password": "<secreto fuera del repositorio>",
  "sslmode": "verify-full",
  "channel_binding": "require"
}
```

Con psycopg, mapear `username` a `user` y proporcionar estos valores como
parámetros de conexión. En JDBC, mapear `username` a `user` y
`channel_binding` al nombre de propiedad que acepte el driver. Cada ruta de
ejecución debe probar compatibilidad del driver, CA, nombre del endpoint y
channel binding. Las pruebas desde Glue Gold y Lambda siguen pendientes.

## Resultados reportados y límites

- La contraseña administrativa fue rotada y la nueva conexión validada.
- Una auditoría independiente desde WSL recuperó exclusivamente los secretos
  de AWS. Se reportaron ambas conexiones aprobadas, identidad y base
  correctas, `USAGE` permitido, `CREATE` denegado, TLS cliente activo,
  `verify-full` y `channel_binding=require`.
- `pg_stat_ssl` devolvió `(False, None)` para ambos usuarios. Es una
  observación diagnóstica compatible con una posible terminación TLS en el
  proxy. No demuestra el estado del transporte interno de Neon.
- Resultado final reportado: **ALL SECRET AUDITS PASSED**.
- El contrato de integración fue comunicado a Juan; la respuesta técnica está
  pendiente.
- El operador informó que `git diff --check`, `terraform fmt -check
  -recursive` y `terraform validate` pasaron. No se ejecutaron de nuevo en
  esta actualización.

Pendientes: pruebas TLS y autorización efectiva desde Glue Gold y Lambda;
roles IAM específicos de esos consumidores; DDL y migraciones dimensionales;
revisión de grants y default privileges de `ceiba_api`; comprobación de
capacidad Neon; y mantener lote 03 reservado para la sustentación final.

Las verificaciones de repositorio realizadas para esta actualización se
limitan a los cuatro archivos autorizados y se distinguen de los resultados
operativos reportados. Terraform, AWS, Neon y Glue no se consultaron ni
ejecutaron en esta actualización.
