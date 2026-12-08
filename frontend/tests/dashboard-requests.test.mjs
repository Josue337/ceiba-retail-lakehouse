import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import ts from "typescript";

test("prioritizes the summary, reuses URLs and drops queued requests without consumers", async () => {
  const source = readFileSync(new URL("../src/lib/dashboard-api.ts", import.meta.url), "utf8");
  const compiled = ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ESNext },
  }).outputText;
  const requests = [];
  const exports = {};
  const mockFetch = (url) => {
    const { promise, resolve } = Promise.withResolvers();
    requests.push({ url, finish: () => resolve(Response.json({ url })) });
    return promise;
  };
  new Function("exports", "fetch", compiled)(exports, mockFetch);
  const fetchData = exports.fetchDashboardData;
  const signal = new AbortController().signal;
  const obsolete = new AbortController();

  const products = fetchData("/api/sales/products", signal, { city: "Bogotá", storeId: "TEST001" });
  const duplicate = fetchData("/api/sales/products", signal, { storeId: "TEST001", city: "Bogotá" });
  const payments = fetchData("/api/sales/payments", signal);
  const discarded = assert.rejects(fetchData("/api/sales/customers", obsolete.signal), { name: "AbortError" });
  const filterCatalog = fetchData("/api/sales/filters", signal);
  const summary = fetchData("/api/sales/summary", signal);
  obsolete.abort();

  assert.equal(requests.length, 2);
  requests[0].finish();
  assert.equal(await products, await duplicate);
  assert.equal(requests[2].url, "/api/sales/summary");
  requests[2].finish();
  await summary;
  await discarded;
  assert.equal(requests[3].url, "/api/sales/filters");
  requests[1].finish();
  requests[3].finish();
  await Promise.all([payments, filterCatalog]);
  assert.equal(requests.length, 4);
});
