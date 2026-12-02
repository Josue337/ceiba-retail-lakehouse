const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const ts = require("typescript");

const routes = [
  "sales/summary", "sales/temporal", "sales/geography", "sales/customers",
  "sales/products", "sales/payments", "sales/targets", "sales/filters",
  "lakehouse/status",
];

for (const base of [
  "https://api.example.test/dev", "https://api.example.test/dev/",
  "http://127.0.0.1:8000",
]) {
  for (const route of routes) {
    test(`preserves the base path and query for ${base}/${route}`, async () => {
      const source = fs.readFileSync(
        path.join(__dirname, "../src/app/api", route, "route.ts"), "utf8"
      );
      const code = ts.transpileModule(source, {
        compilerOptions: { module: ts.ModuleKind.CommonJS },
      }).outputText;
      const exports = {};
      let destination;
      vm.runInNewContext(code, {
        exports, URL, AbortSignal, process: { env: { RETAIL_API_URL: base } },
        require: () => ({ NextResponse: { json: (_data, settings) => settings } }),
        fetch: async (url) => {
          destination = String(url);
          return { status: 200, json: async () => ({}) };
        },
      });
      const result = await exports.GET({ nextUrl: { search: "?value=42" } });
      assert.equal(result.status, 200);
      assert.equal(destination, `${base.replace(/\/+$/, "")}/${route}?value=42`);
    });
  }
}
