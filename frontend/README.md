# Ceiba Retail Analytics

## Descripción

Dashboard de inteligencia comercial desarrollado para el
proyecto académico Ceiba Retail Lakehouse.

El prototipo permite consultar indicadores comerciales,
visualizar tendencias de ventas y aplicar filtros
interactivos sobre datos simulados.

## Responsable

- Juan David Guzman Perez
- Rol: Full Stack Engineer

## Versión

0.1.0 - Dashboard Prototype

## Tecnologías

- Next.js 16.4.6
- React 19.3.0
- TypeScript
- Tailwind CSS 4
- Recharts
- Lucide React
- Node.js 24
- npm

## Funcionalidades implementadas

- Indicadores comerciales dinámicos.
- Ventas totales en pesos colombianos (COP).
- Cantidad de facturas.
- Ticket promedio.
- Clientes únicos.
- Filtros por fechas, ciudad y tienda.
- Restablecimiento de filtros.
- Evolución diaria y mensual de ventas.
- Distribución de ventas por ciudad.
- Navegación adaptable a dispositivos móviles.
- Menú lateral colapsable.
- Temas Ayu Dark y Ayu Light.
- Persistencia de preferencias visuales.
- Validación de rangos de fechas.
- Estado informativo cuando no existen ventas.

## Datos del prototipo

El dashboard utiliza 31.338 facturas simuladas,
correspondientes al periodo enero-septiembre de 2026.

Los datos representan 10 tiendas distribuidas en
5 ciudades colombianas.

No se utilizan datos personales reales ni credenciales
de servicios externos.

## Arquitectura objetivo

Neon OLTP
    -> S3 Landing
    -> Bronze
    -> Silver
    -> Gold
    -> Neon DW
    -> REST API
    -> Dashboard

Actualmente el frontend consume datos simulados locales.
La integración con la API REST y Neon DW está pendiente.

## Estructura del frontend

    frontend/
    ├── src/
    │   ├── app/
    │   ├── components/
    │   │   ├── dashboard/
    │   │   └── layout/
    │   ├── data/
    │   ├── hooks/
    │   ├── lib/
    │   └── types/
    ├── package.json
    ├── package-lock.json
    └── README.md

## Instalación

Desde la raíz del repositorio:

```bash
cd frontend
npm ci
```

## Desarrollo local

```bash
npm run dev
```

Abrir http://localhost:3000 en el navegador.

## Validaciones

```bash
npm run lint
npx tsc --noEmit
npm run build
```

## Ejecución de producción

```bash
npm run build
npm run start
```

## Pruebas funcionales realizadas

- Navegación móvil.
- Cambio entre tema claro y oscuro.
- Adaptación de indicadores y gráficas.
- Evolución diaria de ventas.
- Evolución mensual de ventas.
- Consulta de un solo día.
- Consulta sin resultados.
- Actualización de indicadores mediante filtros.

## Limitaciones actuales

- Los datos son simulados.
- No existe conexión con la API REST.
- No existe conexión directa con Neon DW.
- Los módulos comerciales adicionales están deshabilitados.
- Las gráficas representan periodos con ventas registradas.
- No se ha implementado autenticación.

## Próximas etapas

- Implementación de endpoints REST.
- Integración con Neon DW.
- Consumo de datos reales mediante la API.
- Manejo de errores y estados de carga.
- Despliegue público del dashboard.
