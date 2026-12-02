# Empaquetado local de Lambda — checkpoint 169.2.1

El candidato es `8429940cad9f247421165e920092498ba857712a`, disponible en la
referencia local `origin/feat/advanced-dashboard`. El paquete expone
`backend.handler.lambda_handler` y está dirigido a CPython 3.11 en Amazon
Linux 2, x86_64 y glibc 2.26.
[Guía de empaquetado de AWS Lambda](https://docs.aws.amazon.com/lambda/latest/dg/python-package.html)

## Construcción

Ejecutar desde la raíz con Git, Python 3.11 y el entorno de desarrollo del proyecto
ya disponible en uv. El constructor usa la biblioteca `packaging` que ya está
en ese entorno.

```bash
uv run --locked --no-sync python scripts/build_lambda_bundle.py \
  --revision 8429940cad9f247421165e920092498ba857712a \
  --output-dir dist/lambda-8429940
```

El directorio de salida debe ser nuevo. Para construir sin red, agregar
`--wheelhouse /ruta/a/wheels` y proveer los archivos que describe el manifiesto.
El contenido de los wheels se vuelve a verificar en modo offline.

1. Git resuelve la revisión a un commit completo. `git archive` extrae
   `uv.lock` y los cinco módulos del handler a un directorio temporal. El
   constructor verifica cada archivo extraído contra su blob de Git.
2. El constructor recorre las dependencias transitivas de `boto3` y
   `psycopg[binary]` en ese lock, con los marcadores de CPython 3.11 en Linux
   x86_64. El cliente de Secrets Manager usa Botocore base, por lo que el
   extra `crt` del proyecto queda fuera. Boto3 sí requiere `s3transfer`.
3. Selecciona wheels por etiquetas CPython, ABI y plataforma. Admite wheels
   universales y las etiquetas manylinux x86_64 compatibles con glibc 2.26.
   Verifica tamaño, SHA-256, nombre, versión, etiqueta y `Requires-Python`.
   Las descargas se limitan a las URL HTTPS de `files.pythonhosted.org`
   registradas en el lock. El constructor usa wheels precompilados y
   falla si falta uno compatible. [Especificación de etiquetas de Python](https://packaging.python.org/en/latest/specifications/platform-compatibility-tags/)
4. Empaqueta los módulos y los paquetes importables en la raíz del ZIP,
   junto con sus metadatos y bibliotecas. La lista de archivos fuente excluye
   el servidor local, los archivos de entorno, las claves privadas y los
   demás árboles del repositorio. También excluye Spark, openpyxl, awscrt,
   python-dotenv, pytest, Ruff y los scripts de línea de comandos de los wheels.
5. Escribe el ZIP con orden, fecha y permisos fijos y DEFLATE nivel 9. El
   manifiesto documenta la versión de zlib para repetir los mismos bytes.
   Publica el directorio con el ZIP y `manifest.json` al terminar las
   verificaciones.

La lista de módulos y los extras seleccionados corresponden a este backend.
Si el backend cambia, revisar ambas listas con su responsable antes de
empaquetar el candidato nuevo. Si una revisión futura carece de un wheel
compatible, el constructor devuelve `BLOCKED`. Las alternativas sujetas a
revisión son acordar un pin nuevo con su lock, evaluar Python 3.12 en AL2023
o producir un wheel con un entorno de compilación AL2 y registrar su SHA-256.

## Dependencias exactas

| Paquete | Versión | Etiqueta seleccionada |
| --- | --- | --- |
| boto3 | 1.44.14 | `py3-none-any` |
| botocore | 1.44.14 | `py3-none-any` |
| jmespath | 1.1.0 | `py3-none-any` |
| psycopg | 3.3.9 | `py3-none-any` |
| psycopg-binary | 3.3.9 | `cp311-cp311-manylinux_2_17_x86_64` |
| python-dateutil | 2.9.0.post0 | `py3-none-any` |
| s3transfer | 0.19.3 | `py3-none-any` |
| six | 1.17.0 | `py3-none-any` |
| typing-extensions | 4.16.0 | `py3-none-any` |
| urllib3 | 2.8.0 | `py3-none-any` |

El wheel binario publica las etiquetas `manylinux2014_x86_64` y
`manylinux_2_17_x86_64`, y su SHA-256 coincide con el de `uv.lock`.
Los 16 ELF inspeccionados con `readelf` son x86-64 y ninguna de sus
versiones de símbolos GLIBC requeridas supera 2.26.
[Archivo publicado en PyPI](https://pypi.org/project/psycopg-binary/3.3.9/#psycopg_binary-3.3.9-cp311-cp311-manylinux2014_x86_64.manylinux_2_17_x86_64.whl)

## CA y TLS de Neon

La ruta prevista es `NEON_CA_PATH=/var/task/botocore/cacert.pem`. El archivo
procede del wheel oficial de Botocore 1.44.14, verificado contra la URL, el
tamaño y el SHA-256 del lock. Se usa el bundle público completo de ese
wheel y se registra su SHA-256
`4658f1ddf2d0a9e70c8f760323704c8fb9c0bf2f1f1e7d2dbc5939ca04ea2612`.
El constructor carga el PEM como almacén de confianza y verifica que
contiene ISRG Root X1, con huella DER
`96bcec06264976f37460779acf28c5a7cfe8a3c0aae11a8ffcee05c0bddf08c6`.
[Botocore](https://github.com/boto/botocore)
[Cadena de confianza de Let’s Encrypt](https://letsencrypt.org/certificates/)
[Huella oficial auditada de ISRG Root X1](https://letsencrypt.org/audits/ISRG-2025-WTBR.pdf#page=5)

Neon documenta certificados públicos de Let’s Encrypt. El backend usa
`sslmode=verify-full`, `sslrootcert` con la ruta del bundle y
`channel_binding=require`. El identificador `NEON_API_SECRET_ID` se
configura externamente. La verificación local cubre el contenido del bundle
y los argumentos a libpq con clientes simulados. La cadena del endpoint y
el intercambio SCRAM requieren validación en el entorno administrado.
[Seguridad de conexión de Neon](https://neon.com/blog/postgres-needs-better-connection-security-defaults)
[Parámetros de conexión de libpq](https://www.postgresql.org/docs/18/libpq-connect.html)

## Evidencia local

| Comprobación | Resultado |
| --- | --- |
| ZIP y manifiesto reconstruidos | Igualdad byte a byte con SHA corto, SHA completo y referencia remota local |
| Tamaño del ZIP | 21 992 865 bytes |
| Suma de los tamaños extraídos | 35 870 958 bytes |
| SHA-256 del ZIP | `80dabc5b8206143d5f525bbf4bb5779042bcc28c41990f5c01e006b4c66613be` |
| Inventario | 2 382 archivos, cinco módulos del backend idénticos a sus blobs Git |
| Pruebas de empaquetado | 17 aprobadas |
| Pytest del repositorio | 355 aprobadas, tres módulos Spark omitidos por requerir Glue |
| Calidad | Ruff, formato Ruff y `git diff --check` aprobados |
| Pruebas del candidato | 32 aprobadas en un venv temporal con el ZIP extraído y los tres módulos de pruebas del commit |
| Prueba de humo desde el ZIP | `/health` devolvió 200, Psycopg usó la implementación binaria con libpq 18.6 y los mocks comprobaron la ruta CA y los parámetros TLS estrictos |

Las pruebas del candidato usaron Python 3.11.18 y pytest 9.2.0 en Ubuntu,
con AWS y Neon bloqueados mediante stubs y sockets de Python deshabilitados.
La construcción usó zlib 1.4. La importación en Ubuntu y la inspección ELF
aportan evidencia local de compatibilidad. Se mantiene pendiente la carga
real en Amazon Linux 2 administrado.

La rama `feat/activate-bronze-incremental` mantuvo su HEAD
`9502abdbfee155e7c169eb12276f82b536365ca2`. Las huellas del índice, del diff
staged, del diff unstaged y de los nueve archivos preexistentes sin
seguimiento coincidieron antes y después.

| Entrada | SHA-256 inicial y final |
| --- | --- |
| `git ls-files --stage` | `e0b89c18a1a831a3f61830df596ac02c5de339b089905dce7ecc6e67b1bd19b7` |
| `git diff --cached --binary` | `d2b5c733b5277e968d1a5f12e632c859604037a2494338e17e137704e197ec5e` |
| `git diff --binary` | `412a5edae25247a14428550e774698133c53b46c9d9cee8b9a456314e2f373c2` |

## Validación pendiente en Lambda

- Confirmar el arranque en frío de `backend.handler.lambda_handler` y los
  imports del SDK, urllib3 y Psycopg binario desde `/var/task`. Registrar
  las versiones efectivas de libpq y OpenSSL.
- Verificar que el proceso pueda leer `NEON_CA_PATH` y que el rol autorizado
  resuelva el secreto indicado por `NEON_API_SECRET_ID` con la configuración
  prevista para la función.
- Validar conectividad y autenticación contra Neon con
  `sslmode=verify-full` y `channel_binding=require`. Comprobar que una CA
  ajena o un nombre de host incorrecto causen un fallo de verificación.
- Invocar `/health` y un endpoint de lectura con eventos representativos
  de API Gateway. Verificar el resultado y los registros sin exponer
  valores del secreto ni datos de clientes.
