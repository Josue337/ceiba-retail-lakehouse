const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { createHash } = require("node:crypto");
const fs = require("node:fs");
const https = require("node:https");
const os = require("node:os");
const path = require("node:path");
const { setTimeout: wait } = require("node:timers/promises");
const { chromium } = require(process.env.CEIBA_PLAYWRIGHT_MODULE || "playwright");

const dir = path.join(__dirname, "..");
const port = Number(process.env.CEIBA_TEST_PORT ?? 3477);
const origin = `https://127.0.0.1:${port}`;
const code = "c".repeat(64);
const realUpstream = process.env.CEIBA_BROWSER_LOCAL_UPSTREAM;
if (realUpstream) assert.match(realUpstream, /^http:\/\/127\.0\.0\.1:\d+$/);
Object.assign(process.env, {
  NODE_ENV: "production",
  DASHBOARD_ORIGIN: origin,
  DASHBOARD_ACCESS_CODE_SHA256: createHash("sha256").update(code).digest("hex"),
  DASHBOARD_SESSION_KEY: "d".repeat(64),
  AWS_ACCESS_KEY_ID: "AKIDEXAMPLEBROWSER",
  AWS_SECRET_ACCESS_KEY: "fake-browser-test-secret",
  AWS_SESSION_TOKEN: "fake-browser-test-session",
  AWS_EC2_METADATA_DISABLED: "true",
});
delete process.env.AWS_PROFILE;
delete process.env.AWS_CREDENTIAL_EXPIRATION;

const contract = fs.readFileSync(path.join(dir, "../backend/ENDPOINTS.md"), "utf8");
const fixtures = Object.fromEntries(Array.from(
  contract.matchAll(/^### GET (\/\S+)\n[\s\S]*?```json\n([^\n]+)\n```/gm),
  ([, route, json]) => [route, JSON.parse(json)]
));
assert.equal(Object.keys(fixtures).length, 10);
fixtures["/sales/geography"].stores[0].latitude = 4.71;
fixtures["/sales/geography"].stores[0].longitude = -74.07;
fixtures["/sales/filters"].cities.push("Otra ciudad sintética");

const requests = [];
let summary = fixtures["/sales/summary"];
let productsStatus = 200;
let analyticalInFlight = 0;
let peakAnalytical = 0;
const originalFetch = global.fetch;
global.fetch = async (input, init) => {
  const url = new URL(typeof input === "string" || input instanceof URL ? input : input.url);
  if (url.origin === origin) return originalFetch(input, init);
  assert.equal(url.hostname, "y7s7070fsb.execute-api.us-east-2.amazonaws.com");
  assert.ok(url.pathname.startsWith("/dev/"));
  const route = url.pathname.slice(4);
  const headers = new Headers(init?.headers ?? input.headers);
  if (route !== "/health") {
    assert.match(headers.get("authorization"), /\/us-east-2\/execute-api\/aws4_request/);
    assert.equal(headers.get("x-amz-security-token"), process.env.AWS_SESSION_TOKEN);
    assert.equal(headers.get("cookie"), null);
  }
  requests.push({ route, search: Object.fromEntries(url.searchParams) });
  if (route !== "/health") peakAnalytical = Math.max(peakAnalytical, ++analyticalInFlight);
  try {
    if (realUpstream) {
      const response = await originalFetch(realUpstream + route + url.search);
      const bytes = await response.arrayBuffer();
      return new Response(bytes, { status: response.status, headers: response.headers });
    }
    await wait(180);
    if (route === "/sales/products" && productsStatus !== 200) {
      return Response.json({ error: "upstream private diagnostic" }, { status: productsStatus });
    }
    const data = route === "/sales/summary" ? summary : fixtures[route];
    assert.ok(data, route);
    return Response.json(data);
  } finally {
    if (route !== "/health") analyticalInFlight--;
  }
};

async function run() {
  const next = require("next");
  const app = next({ dir, dev: false, hostname: "127.0.0.1", port });
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), "ceiba-browser-"));
  const key = path.join(temp, "key.pem");
  const cert = path.join(temp, "cert.pem");
  execFileSync("openssl", ["req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
    "-subj", "/CN=127.0.0.1", "-keyout", key, "-out", cert], { stdio: "ignore" });
  const server = https.createServer({ key: fs.readFileSync(key), cert: fs.readFileSync(cert) });
  let browser;
  try {
    await app.prepare();
    server.on("request", app.getRequestHandler());
    await new Promise((resolve, reject) => server.once("error", reject).listen(port, "127.0.0.1", resolve));
    browser = await chromium.launch({ args: ["--no-sandbox"] });
    const context = await browser.newContext({ ignoreHTTPSErrors: true, viewport: { width: 1440, height: 1000 } });
    await context.route("**/*", async (route) => {
      const url = new URL(route.request().url());
      if (url.origin === origin) return route.continue();
      // Keep map markers and controls visible with an offline placeholder tile.
      if (url.hostname === "tile.openstreetmap.org") return route.fulfill({
        contentType: "image/svg+xml",
        body: '<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256"><path fill="#e7edf1" d="M0 0h256v256H0z"/><path fill="none" stroke="#cfd9e2" d="M0 0h256v256H0z"/></svg>',
      });
      return route.abort();
    });
    const page = await context.newPage();
    const pageErrors = [];
    page.on("pageerror", (error) => pageErrors.push(error.message));
    const lookup = (name) => page.getByText(name, { exact: true }).first();
    const refresh = () => page.getByRole("button", { name: "Actualizar datos", exact: true });
    const salesCard = () => page.locator(".report-kpi").filter({ hasText: "Ventas totales" });
    const money = (value) => new Intl.NumberFormat("es-CO", {
      style: "currency", currency: "COP", maximumFractionDigits: 2,
    }).format(value);
    const clientFiles = fs.readdirSync(path.join(dir, ".next/static"), { recursive: true });
    for (const name of clientFiles.filter((file) => /\.js$/.test(file))) {
      const bundle = fs.readFileSync(path.join(dir, ".next/static", name), "utf8");
      for (const secret of [process.env.AWS_SECRET_ACCESS_KEY, process.env.AWS_SESSION_TOKEN,
        process.env.AWS_ACCESS_KEY_ID, process.env.DASHBOARD_SESSION_KEY, "DASHBOARD_ACCESS_CODE_SHA256"]) {
        assert.ok(!bundle.includes(secret), "client bundle contains server-only material");
      }
    }
    const evidence = process.env.CEIBA_EVIDENCE_DIR;
    if (evidence) fs.mkdirSync(evidence, { recursive: true });

    for (const [route, status] of [["sales/summary", 401], ["sales/unknown", 404], ["health", 200]]) {
      const response = await context.request.get(`${origin}/api/${route}`);
      assert.equal(response.status(), status);
    }
    assert.equal((await context.request.head(origin + "/api/sales/summary")).status(), 405);
    await page.goto(origin);
    await lookup("Acceso a Ceiba Retail Analytics").waitFor();
    await page.getByLabel("Código de acceso").fill("incorrecto");
    await page.getByRole("button", { name: "Ingresar" }).click();
    await lookup("Código de acceso incorrecto.").waitFor();
    await page.getByLabel("Código de acceso").fill(code);
    await page.getByRole("button", { name: "Ingresar" }).click();
    await lookup("Consultando…").waitFor();
    if (realUpstream) {
      await salesCard().locator(".report-kpi-value").waitFor();
      assert.equal(requests.some(({ route }) => route === "/sales/products"), false);
      const productsLink = page.locator('a.overview-detail[href="/productos"]');
      const full = page.waitForResponse((response) => response.url().endsWith("/api/sales/products"));
      await productsLink.click();
      await lookup("Cargando rendimiento de productos...").waitFor();
      const fullResponse = await full;
      assert.equal(fullResponse.status(), 200);
      assert.ok((await fullResponse.json()).summary.invoiceCount > 0);
      await lookup("Ventas por categoría").waitFor();
      await page.getByLabel("Fecha inicial").fill("2025-01-01");
      const filtered = page.waitForResponse((response) => response.url().includes("/api/sales/products?") &&
        response.url().includes("endDate=2025-01-31"));
      await page.getByLabel("Fecha final").fill("2025-01-31");
      assert.equal((await filtered).status(), 200);
      await lookup("Ventas por categoría").waitFor();
      await page.getByRole("link", { name: "Volver al tablero" }).click();
      assert.equal(await page.getByLabel("Fecha inicial").inputValue(), "2025-01-01");
      assert.equal(await page.getByLabel("Fecha final").inputValue(), "2025-01-31");
      await refresh().click();
      await page.getByText(/Última actualización:/).waitFor();
      assert.ok(peakAnalytical <= 2);
      assert.deepEqual(pageErrors, []);
      console.log("PASS PostgreSQL: acceso, KPI, Productos bajo demanda, rango explícito, navegación y refresco");
      return;
    }
    await salesCard().getByText(money(summary.totalSales), { exact: true }).waitFor();
    const cookie = (await context.cookies()).find(({ name }) => name === "__Host-ceiba-session");
    assert.ok(cookie?.secure && cookie.httpOnly && cookie.sameSite === "Strict");
    assert.equal(await page.evaluate(() => document.cookie.includes("ceiba-session")), false);
    assert.equal(await page.locator(".overview-kpis .report-kpi").count(), 5);
    assert.equal(await page.locator(".overview-grid .overview-detail").count(), 8);
    assert.equal(requests.find(({ route }) => !["/health", "/sales/filters"].includes(route))?.route, "/sales/summary");
    assert.equal(requests.some(({ route }) => route === "/sales/products"), false);
    await page.getByText("Mapa de ventas por municipio", { exact: true }).scrollIntoViewIfNeeded();
    await page.locator(".leaflet-interactive").first().waitFor();
    await page.evaluate(() => window.scrollTo(0, 0));
    console.log("PASS: acceso, sesión Secure/HttpOnly, carga inicial, cinco KPI, siete gráficas y mapa");

    for (const [label, width, height] of [["escritorio", 1440, 1000], ["tableta", 820, 1100], ["movil", 390, 844]]) {
      await page.setViewportSize({ width, height });
      await page.evaluate(() => document.fonts.ready);
      await page.waitForFunction(() => document.documentElement.scrollWidth <= window.innerWidth);
      if (evidence) await page.screenshot({ path: path.join(evidence, label + ".png"), fullPage: true });
    }
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.getByRole("button", { name: "Activar modo oscuro" }).click();
    assert.equal(await page.locator(".report-shell").evaluate((node) => node.style.colorScheme), "dark");
    if (evidence) await page.screenshot({ path: path.join(evidence, "modo-oscuro.png"), fullPage: true });
    await page.getByRole("button", { name: "Activar modo claro" }).click();
    console.log("PASS: escritorio, tableta, móvil y modo oscuro");

    const cityChart = page.locator(".overview-panel").filter({ hasText: "Ventas por ciudad" });
    const cityCanvas = cityChart.locator("canvas").first();
    const chartBox = await cityCanvas.boundingBox();
    assert.ok(chartBox);
    await cityCanvas.click({ position: { x: Math.round(chartBox.width * 0.6), y: 80 } });
    await page.waitForFunction(() => document.querySelector("select[aria-labelledby=report-filter-city]")?.value === "Ciudad sintética");
    await page.getByLabel("Fecha inicial").fill("2026-07-01");
    await page.getByLabel("Fecha final").fill("2026-07-31");
    await page.getByLabel("Tienda", { exact: true }).selectOption("SYN-01");
    assert.equal(requests.some(({ route }) => route === "/sales/products"), false);
    await page.setViewportSize({ width: 1440, height: 650 });
    await page.evaluate(() => window.scrollTo(0, 0));
    await salesCard().getByText(money(summary.totalSales), { exact: true }).waitFor();
    await page.waitForFunction(() => document.querySelectorAll(".overview-state[role=status]").length === 0);
    const before = requests.length;
    summary = { totalSales: 247.91, invoiceCount: 2, averageTicket: 123.955, customerCount: 1 };
    await refresh().click();
    await lookup("Actualizando datos…").waitFor();
    await salesCard().getByText(money(247.91), { exact: true }).waitFor();
    await page.getByText(/Última actualización:/).waitFor();
    const refreshed = requests.slice(before);
    assert.ok(refreshed.some(({ route }) => route === "/sales/summary"));
    assert.ok(refreshed.some(({ route }) => route === "/lakehouse/status"));
    assert.ok(refreshed.every(({ route }) => !["/sales/products", "/sales/payments", "/sales/customers"].includes(route)));
    assert.equal(new Set(refreshed.map(({ route }) => route)).size, refreshed.length);
    assert.ok(peakAnalytical <= 2);
    for (const { route, search } of refreshed) {
      if (!["/sales/filters", "/lakehouse/status"].includes(route)) {
        assert.deepEqual(search, { startDate: "2026-07-01", endDate: "2026-07-31", city: "Ciudad sintética", storeId: "SYN-01" });
      }
    }
    assert.equal(await page.getByLabel("Ciudad", { exact: true }).inputValue(), "Ciudad sintética");
    assert.equal(await page.getByLabel("Tienda", { exact: true }).inputValue(), "SYN-01");
    if (evidence) await page.screenshot({ path: path.join(evidence, "actualizacion.png") });
    console.log("PASS: filtro desde la gráfica, filtros combinados, consultas visibles sin duplicados y nuevo KPI");

    for (const [route, heading] of [
      ["ventas", "Ventas por día"], ["tiendas", "Detalle de establecimientos"],
      ["clientes", "Segmentación por frecuencia"], ["productos", "Ventas por categoría"],
      ["pagos", "Conciliación financiera"], ["metas", "Detalle por tienda y mes"],
    ]) {
      await page.locator(`a.overview-detail[href="/${route}"]`).first().click();
      await lookup(heading).waitFor();
      assert.equal(await page.getByLabel("Fecha inicial").inputValue(), "2026-07-01");
      await page.getByRole("link", { name: "Volver al tablero" }).click();
      await refresh().waitFor();
    }
    await page.getByRole("link", { name: "Monitorización técnica de Lakehouse" }).click();
    await lookup("Publicaciones registradas").waitFor();
    if (evidence) await page.screenshot({ path: path.join(evidence, "monitoreo.png"), fullPage: true });
    await page.getByRole("link", { name: "Volver al tablero" }).click();
    console.log("PASS: navegación entre seis informes y monitoreo, con filtros conservados");

    fixtures["/lakehouse/status"].latestPublication.executionId = "00000000-0000-4000-8000-000000000002";
    productsStatus = 404;
    await page.getByLabel("Fecha final").fill("2026-07-30");
    summary = { totalSales: 0, invoiceCount: 0, averageTicket: 0, customerCount: 0 };
    await refresh().click();
    await lookup("No hay facturas aprobadas para los filtros seleccionados.").waitFor();
    await lookup("Monitorización detectó un cambio de publicación Gold.").waitFor();
    const productPanel = page.locator(".overview-panel").filter({ hasText: "Productos más vendidos" });
    await productPanel.getByRole("button", { name: "Consultar productos" }).click();
    await lookup("Este endpoint todavía no está disponible.").waitFor();
    productsStatus = 403;
    await productPanel.getByRole("button", { name: "Reintentar" }).click();
    await lookup("La API rechazó la autorización del servidor.").waitFor();
    productsStatus = 200;
    await productPanel.getByRole("button", { name: "Reintentar" }).click();
    await productPanel.locator("canvas").first().waitFor();
    assert.equal(await page.getByLabel("Tienda", { exact: true }).inputValue(), "SYN-01");
    assert.deepEqual(pageErrors, []);
    await page.getByRole("button", { name: "Cerrar sesión" }).click();
    await lookup("Acceso a Ceiba Retail Analytics").waitFor();
    assert.equal((await context.request.get(origin + "/api/sales/summary")).status(), 401);
    console.log("PASS: datos vacíos, 404, 403, reintento, cierre de sesión y cero errores de página");
  } finally {
    await browser?.close();
    server.closeAllConnections();
    if (server.listening) await new Promise((resolve) => server.close(resolve));
    await app.close();
    fs.rmSync(temp, { recursive: true, force: true });
  }
}

run().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
