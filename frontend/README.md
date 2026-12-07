# Ceiba Retail Analytics

Dashboard de inteligencia comercial del proyecto académico Ceiba Retail
Lakehouse. Usa Next.js, React, TypeScript, Tailwind CSS, TanStack Query, ECharts
y Leaflet. Los informes comerciales y de monitorización consultan la API REST
a través de los proxies de Next.js.

## Ejecución local

Requiere Node.js 24 y una instancia de la API existente. Para usar el adaptador
local, el Data Warehouse debe estar accesible en `127.0.0.1:55432` con la
configuración y las credenciales autorizadas del proyecto. Con
`LOCAL_DW_PASSWORD` ya exportada en la sesión, ejecuta desde la raíz:

```bash
uv sync --locked
uv run python -m backend.local_server
```

En otra terminal, desde la raíz:

```bash
cd frontend
npm ci
RETAIL_API_URL=http://127.0.0.1:8000 npm run dev
```

Abre `http://localhost:3000`. También puedes indicar en `RETAIL_API_URL` la
URL base de una API existente y autorizada, incluyendo su etapa cuando
corresponda.

## Revisión

- Empieza en Vista general. Reúne cinco KPIs, siete gráficos comerciales y
  el mapa municipal. Usa «Ver detalle» en cada panel y «Volver al tablero»
  desde cada informe. La selección de filtros se conserva durante el recorrido.
- Abre Lakehouse desde «Monitorización técnica» en la esquina superior derecha.
  El control de tema está a su lado. En una sesión sin preferencia guardada,
  el tablero se abre en modo claro.
- Cambia fechas, ciudad y tienda. Las fechas vacías incluyen todo el período.
  Los segmentadores comerciales conservan su selección al cambiar de informe.
- Prueba los rankings geográficos sin ciudad ni tienda seleccionadas. Una barra
  que corresponde a una ciudad del catálogo aplica el segmentador de ciudad.
  En Tiendas, el ranking de establecimientos también puede aplicar el
  segmentador de tienda. Los mismos filtros están disponibles con el teclado
  mediante los selectores.
- En Metas, la barra llega a su límite al alcanzar el 100 %. La cifra muestra
  el valor reportado completo. Los meses parciales quedan fuera del cálculo de
  cumplimiento.
- Revisa el informe a tamaño de escritorio y móvil. En pantallas estrechas,
  los paneles se apilan.

Desde `frontend/`:

```bash
node --test --test-isolation=none tests/*.test.cjs
npm run lint
npx --no-install tsc --noEmit --incremental false
npm run build
```
