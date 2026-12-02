# Metadatos del secreto HMAC de clientes

Secrets Manager administra únicamente el contenedor
`ceiba-retail-lakehouse/dev/customer-hmac`. Terraform crea sus metadatos y
exporta el ARN desde `module.security` y el root. La ventana de recuperación
es de siete días. No se configura rotación automática ni se guarda un
`SecretString` en Terraform. La publicación inicial de una versión queda a
cargo del procedimiento seguro autorizado.

## Contrato de versión

La futura clave HMAC tiene exactamente 32 bytes generados de forma
criptográficamente segura. Su representación almacenada será el Base64
canónico de esos bytes, como texto directo en `SecretString`, sin objeto JSON,
prefijo, sufijo ni salto de línea. El consumidor decodifica Base64 en modo
estricto, comprueba que el resultado tenga exactamente 32 bytes y rechaza
representaciones no canónicas.

Al publicar la primera versión, el operador autorizado registra el `VersionId`
devuelto en un almacén de configuración restringido y de solo lectura para
Gold. La tarea Gold recuperará la versión mediante ARN y `VersionId` explícito,
no mediante una resolución implícita de la versión actual. La identidad,
fecha, referencia del artefacto y periodo de datos de cada ejecución deberán
quedar vinculados al `VersionId` sin registrar el valor secreto. Antes de
republicar o sustituir una versión hay que evaluar la reproducibilidad de los
hashes previos y conservar las versiones necesarias durante el plazo acordado.

## Acceso futuro de Gold

El ARN exportado no concede acceso. Una vez aprobado el contrato operativo,
la función que habilite Gold debe añadir `secretsmanager:GetSecretValue` a su
rol dedicado, limitado al ARN exacto de este secreto y a un
`secretsmanager:VersionId` explícito aprobado. No conceder acceso a los roles
existentes de Bronze histórico o incremental, Lambda ni diagnóstico EMRFS.
El proceso de provisión de la versión debe ejecutarse con una identidad
operativa independiente, con permisos temporales y auditados. No recuperar ni
mostrar el valor desde Terraform, estado, planes, logs o reportes.

Esta entrega no crea versiones, políticas IAM, roles de Gold, rotación ni
recursos de DynamoDB. La futura integración requiere revisar el contrato de
ejecución Gold y probar recuperación y decodificación sin escribir la clave
en logs o artefactos.
