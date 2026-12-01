# Responsabilidades y coordinación del equipo

Vigente desde el 1 de diciembre de 2026 para la segunda fase de Ceiba Retail
Lakehouse.

## Matriz de responsabilidades

| Área | Josue — Cloud Engineer y DevOps | Juan David Guzman Perez — Data Engineer y Full Stack Engineer |
|---|---|---|
| Plataforma | Terraform; aprovisionamiento de S3, Glue Jobs, IAM, DynamoDB, Secrets Manager y CloudWatch | Mantenimiento del código Bronze existente y validación funcional de sus contratos |
| Datos | Ingesta histórica e incremental y aprovisionamiento de Neon DW | Procesamiento incremental Bronze; implementación Silver y Gold; deduplicación y calidad de datos |
| Serving | Infraestructura Lambda y API Gateway; Step Functions; despliegues y control presupuestario | Modelo dimensional; scripts SQL y publicación en Neon DW; lógica funcional Lambda y endpoints REST |
| Experiencia y calidad | Seguridad operativa, observabilidad y preparación de despliegues | Frontend y dashboard; pruebas funcionales de transformaciones, API e interfaz |

Las responsabilidades se complementan: Josue administra infraestructura y
despliegues; Juan desarrolla las transformaciones y la funcionalidad de datos y
aplicación. Los dos coordinan interfaces que cruzan esas áreas.

## Mecanismos de coordinación

1. Mantener tareas en ramas enfocadas y abrir Pull Requests pequeños con
   Conventional Commits; cada integrante conserva la autoría de su trabajo.
2. Acordar antes de implementar los contratos de Landing/Bronze a Silver, Gold
   a Neon DW y API a dashboard. Registrar claves de negocio, esquemas, tipos,
   reglas de calidad, manejo de errores y criterios de aceptación.
3. Para un despliegue, Juan entrega artefactos, configuración requerida y
   evidencia de validación funcional; Josue revisa IAM, recursos, costos,
   observabilidad y procedimiento de despliegue. Coordinar dependencias y
   reversión en el Pull Request correspondiente.
4. Mantener separadas las pruebas de código, la integración en Git, la evidencia
   de despliegue y la reconciliación de datos. No declarar un resultado de una
   categoría basándose solo en otra.
5. Revisar `PROJECT_STATUS.md` al iniciar trabajo y actualizarlo al cerrar un
   hito. Evitar datos personales, credenciales y secretos en Git o en reportes.
6. Procesar el lote 03 únicamente durante la demostración final acordada.

Luis Vanegas dejó el equipo el 1 de diciembre de 2026. Se conserva su
reconocimiento y autoría histórica; el estado de revocación de sus accesos está
pendiente de verificación.

## Prioridades de entrega

### Segunda entrega — 2 de diciembre de 2026

- Ingesta incremental de los lotes 01 y 02.
- Procesamiento Bronze incremental.
- Silver con deduplicación y controles de calidad.
- Gold con modelo dimensional.
- Neon Data Warehouse.
- Al menos un endpoint REST funcional.

### Entrega final — 9 de diciembre de 2026

- Orquestación con Step Functions e integración completa.
- Dashboard público.
- Procesamiento del lote 03 durante la demostración.
- Validación y destrucción controlada de la infraestructura, registrando
  evidencia.
