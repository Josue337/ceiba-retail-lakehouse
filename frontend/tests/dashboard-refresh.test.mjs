import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { setTimeout as delay } from "node:timers/promises";

import { QueryClient, QueryObserver } from "@tanstack/react-query";
import ts from "typescript";

const monitorKey = ["dashboard", "lakehouse-status"];
const source = readFileSync(new URL("../src/lib/dashboard-refresh.ts", import.meta.url), "utf8");
const compiled = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.CommonJS },
}).outputText;

test("refresh limits new requests to active queries and reuses requests in flight", async (t) => {
  const client = new QueryClient({
    defaultOptions: { queries: { staleTime: 30_000, retry: false } },
  });
  t.after(() => client.clear());
  const requests = new Map();
  let concurrent = 0;
  let peak = 0;

  function options(name) {
    return {
      queryKey: name === "monitor" ? monitorKey : ["dashboard", name],
      async queryFn() {
        requests.set(name, (requests.get(name) ?? 0) + 1);
        peak = Math.max(peak, ++concurrent);
        await delay(10);
        concurrent -= 1;
        if (name === "failure") throw new Error("Simulated HTTP failure");
        if (name === "monitor") return { latestPublication: { executionId: "new" } };
        return "ok";
      },
    };
  }

  const exports = {};
  // Load the production refresh module with an in-memory monitor query.
  new Function("require", "exports", compiled)((name) => {
    assert.equal(name, "@/hooks/use-lakehouse-status");
    return { lakehouseStatusOptions: () => options("monitor") };
  }, exports);
  const { refreshDashboard } = exports;

  client.setQueryData(monitorKey, { latestPublication: { executionId: "old" } });
  for (const name of ["visible", "failure", "joined"]) {
    const query = options(name);
    client.setQueryData(query.queryKey, "cached");
    t.after(new QueryObserver(client, query).subscribe(() => {}));
  }
  const dormant = options("dormant");
  client.setQueryData(dormant.queryKey, "cached");

  assert.deepEqual(await refreshDashboard(client), { failures: 1, publicationChanged: true });
  assert.deepEqual(Object.fromEntries(requests), { visible: 1, failure: 1, joined: 1, monitor: 1 });
  assert.equal(peak, 1);
  assert.equal(client.getQueryState(dormant.queryKey).isInvalidated, true);

  const pending = client.fetchQuery({ ...options("joined"), staleTime: 0 });
  assert.equal((await refreshDashboard(client)).failures, 1);
  await pending;
  assert.equal(requests.get("joined"), 2);
});

test("revalidates an older in-flight read after observing a new publication", async (t) => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  t.after(() => client.clear());
  const key = ["dashboard", "sales-summary", {}];
  const old = Promise.withResolvers();
  const monitorChecked = Promise.withResolvers();
  let reads = 0;
  const summary = {
    queryKey: key,
    queryFn: () => ++reads === 1 ? old.promise : Promise.resolve("new snapshot"),
  };
  const exports = {};
  new Function("require", "exports", compiled)(() => ({
    lakehouseStatusOptions: () => ({
      queryKey: monitorKey,
      queryFn: () => {
        monitorChecked.resolve();
        return { latestPublication: { executionId: "new" } };
      },
    }),
  }), exports);

  client.setQueryData(monitorKey, { latestPublication: { executionId: "old" } });
  t.after(new QueryObserver(client, summary).subscribe(() => {}));
  const refresh = exports.refreshDashboard(client);
  await monitorChecked.promise;
  assert.equal(reads, 1);
  old.resolve("old snapshot");
  assert.deepEqual(await refresh, { failures: 0, publicationChanged: true });
  assert.equal(reads, 2);
  assert.equal(client.getQueryData(key), "new snapshot");
});
