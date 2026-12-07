const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const ts = require("typescript");

const origin = "https://dashboard.example.test";
const upstream = "https://y7s7070fsb.execute-api.us-east-2.amazonaws.com/dev";
const code = "a".repeat(64);
const env = {
  NODE_ENV: "production",
  DASHBOARD_ORIGIN: origin,
  DASHBOARD_ACCESS_CODE_SHA256: createHash("sha256").update(code).digest("hex"),
  DASHBOARD_SESSION_KEY: "b".repeat(64),
};
const initialIdentity = {
  accessKeyId: "AKIDEXAMPLE",
  secretAccessKey: "synthetic-aws-secret-only-for-testing",
  sessionToken: "synthetic+session/token=",
};
const routes = [
  "sales/summary", "sales/temporal", "sales/geography", "sales/customers",
  "sales/products", "sales/payments", "sales/targets", "sales/filters",
  "lakehouse/status",
];

function harness(fetch) {
  const root = path.join(__dirname, "../src");
  const modules = new Map();
  let identity = initialIdentity;
  let resolved = 0;
  const settings = { ...env };
  const abort = { any: AbortSignal.any, timeout: () => AbortSignal.timeout(1000) };

  function load(filename) {
    if (modules.has(filename)) return modules.get(filename);
    const source = fs.readFileSync(filename, "utf8");
    const compiled = ts.transpileModule(source, {
      compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
    }).outputText;
    const exports = {};
    modules.set(filename, exports);
    const requireFrom = (name) => {
      if (name === "server-only") return {};
      if (name === "@aws-sdk/credential-providers") return {
        fromNodeProviderChain: () => async () => { resolved++; return identity; },
      };
      if (name.startsWith("@/")) return load(path.join(root, name.slice(2) + ".ts"));
      if (name.startsWith(".")) return load(path.resolve(path.dirname(filename), name + ".ts"));
      return require(name);
    };
    new Function("exports", "require", "process", "fetch", "AbortSignal", compiled)(
      exports, requireFrom, { env: settings }, fetch, abort
    );
    return exports;
  }

  const session = load(path.join(root, "app/api/session/route.ts"));
  async function cookie() {
    const response = await session.POST(new Request(origin + "/api/session", {
      method: "POST", headers: { Origin: origin, "Content-Type": "text/plain" }, body: code,
    }));
    assert.equal(response.status, 200);
    const header = response.headers.get("set-cookie");
    assert.match(header, /^__Host-ceiba-session=.*; Path=\/; HttpOnly; SameSite=Strict; Max-Age=7200; Secure$/);
    return header.split(";")[0];
  }
  return {
    session, cookie, settings, abort,
    proxy: () => load(path.join(root, "lib/server/retail-proxy.ts")),
    route: (route) => load(path.join(root, "app/api", route, "route.ts")),
    rotate: (value) => { identity = value; },
    resolutions: () => resolved,
  };
}

const request = (route, cookie, suffix = "") => new Request(origin + "/api/" + route + suffix, {
  headers: cookie ? { Cookie: cookie, Authorization: "browser-header", "X-Amz-Security-Token": "browser-token" } : {},
});

test("public health and the nine authenticated paths preserve the dev stage", async () => {
  const calls = [];
  const h = harness(async (url, options) => {
    calls.push([url, options]);
    return Response.json({ ok: true });
  });
  const health = await h.route("health").GET(request("health", null, "?ignored=true"));
  assert.equal(health.status, 200);
  assert.deepEqual(calls[0][1].headers, {});
  const cookie = await h.cookie();
  for (const route of routes) {
    assert.equal((await h.route(route).GET(request(route, cookie))).status, 200);
  }
  assert.deepEqual(calls.map(([url]) => url), ["health", ...routes].map((route) => upstream + "/" + route));
});

test("SigV4 signs the stage, RFC3986 query and temporary session token", async (t) => {
  t.mock.timers.enable({ apis: ["Date"], now: new Date("2026-12-07T12:00:00Z") });
  const h = harness(async (url, options) => {
    assert.equal(url, upstream + "/sales/summary?city=Medell%C3%ADn%20%2B%20%21&endDate=2026-07-31&startDate=2026-07-01&storeId=T%2F1");
    assert.equal(options.redirect, "error");
    assert.equal(options.cache, "no-store");
    assert.equal(options.headers["x-amz-security-token"], initialIdentity.sessionToken);
    assert.equal(options.headers.authorization,
      "AWS4-HMAC-SHA256 Credential=AKIDEXAMPLE/20261207/us-east-2/execute-api/aws4_request, " +
      "SignedHeaders=host;x-amz-content-sha256;x-amz-date;x-amz-security-token, " +
      "Signature=a2c9c57801ebedc9a3bdb54f38362a6aedea6fc449270467cd3e711b89110748");
    assert.equal(options.headers.cookie, undefined);
    return Response.json({ totalSales: 120.35 });
  });
  const cookie = await h.cookie();
  const response = await h.route("sales/summary").GET(request("sales/summary", cookie,
    "?storeId=T%2F1&city=Medell%C3%ADn+%2B+%21&startDate=2026-07-01&endDate=2026-07-31"));
  assert.equal(response.status, 200);
  assert.equal(response.headers.get("cache-control"), "private, no-store");
  assert.deepEqual(await response.json(), { totalSales: 120.35 });
});

test("refuses anonymous, forged, expired, misconfigured and forbidden requests before signing", async (t) => {
  t.mock.timers.enable({ apis: ["Date"], now: new Date("2026-12-07T12:00:00Z") });
  const h = harness(() => assert.fail("upstream should not be reached"));
  const route = h.route("sales/summary");
  const cookie = await h.cookie();
  assert.equal((await route.GET(request("sales/summary"))).status, 401);
  assert.equal((await route.GET(request("sales/summary", cookie + "0"))).status, 401);
  assert.equal((await h.proxy().retailGet("/https://internal/")(request("ignored", cookie))).status, 404);
  assert.equal((await route.HEAD()).status, 405);
  assert.equal((await route.GET(new Request(origin, { method: "POST" }))).status, 405);
  t.mock.timers.tick(7200000);
  assert.equal((await route.GET(request("sales/summary", cookie))).status, 401);
  h.settings.DASHBOARD_ORIGIN = "http://dashboard.example.test";
  assert.equal((await route.GET(request("sales/summary"))).status, 503);
  assert.equal(h.resolutions(), 0);
});

test("validates every filter before AWS and rejects all query parameters on fixed routes", async () => {
  const h = harness(() => assert.fail("upstream should not be reached"));
  const cookie = await h.cookie();
  for (const search of [
    "?startDate=2026-02-30", "?startDate=0000-01-01", "?startDate=+2026-07-01",
    "?startDate=2026-07-30&endDate=2026-07-01", "?city=A&city=B", "?city=%00", "?city=+",
    "?city=%XX", "?city=%FF", "?city=" + "x".repeat(101), "?target=https://internal",
  ]) {
    assert.equal((await h.route("sales/summary").GET(request("sales/summary", cookie, search))).status, 400, search);
  }
  for (const route of ["sales/filters", "lakehouse/status"]) {
    assert.equal((await h.route(route).GET(request(route, cookie, "?city=A"))).status, 400);
  }
  assert.equal(h.resolutions(), 0);
});

test("uses refreshed provider credentials and refuses permanent keys in production", async () => {
  const tokens = [];
  const h = harness(async (_url, { headers }) => {
    tokens.push(headers["x-amz-security-token"]);
    return Response.json({});
  });
  const cookie = await h.cookie();
  const query = () => h.route("sales/summary").GET(request("sales/summary", cookie));
  assert.equal((await query()).status, 200);
  h.rotate({ ...initialIdentity, sessionToken: "second-session" });
  assert.equal((await query()).status, 200);
  h.rotate({ ...initialIdentity, sessionToken: undefined });
  assert.equal((await query()).status, 503);
  assert.deepEqual(tokens, [initialIdentity.sessionToken, "second-session"]);
});

test("normalizes upstream errors without forwarding bodies or headers", async () => {
  let status, headers;
  const h = harness(async () => new Response(JSON.stringify(initialIdentity), { status, headers }));
  const cookie = await h.cookie();
  for (const [upstream, proxy, error] of [
    [400, 400, "invalid_filters"], [401, 403, "upstream_authorization"], [403, 403, "upstream_authorization"],
    [404, 404, "endpoint_unavailable"], [429, 429, "rate_limit"], [503, 503, "upstream_unavailable"],
    [302, 503, "upstream_unavailable"], [403, 404, "endpoint_unavailable"],
  ]) {
    status = upstream;
    headers = { Location: "https://elsewhere.invalid/", "Set-Cookie": "leak=1" };
    if (upstream === 403 && proxy === 404) headers["x-amzn-errortype"] = "MissingAuthenticationTokenException";
    const response = await h.route("sales/summary").GET(request("sales/summary", cookie));
    assert.equal(response.status, proxy);
    assert.deepEqual(await response.json(), { error });
    assert.equal(response.headers.get("location"), null);
    assert.equal(response.headers.get("set-cookie"), null);
  }
});

test("distinguishes network failure and timeout", async () => {
  let timeout = false;
  const h = harness(async (_url, { signal }) => {
    if (!timeout) throw new Error(initialIdentity.secretAccessKey);
    await new Promise((_, reject) => {
      const timer = setTimeout(() => reject(new Error("mock not aborted")), 500);
      signal.addEventListener("abort", () => {
        clearTimeout(timer);
        reject(signal.reason);
      }, { once: true });
    });
  });
  const cookie = await h.cookie();
  const query = () => h.route("sales/summary").GET(request("sales/summary", cookie));
  const failure = await query();
  assert.equal(failure.status, 503);
  assert.deepEqual(await failure.json(), { error: "connectivity" });
  timeout = true;
  h.abort.timeout = () => AbortSignal.timeout(100);
  assert.deepEqual(await (await query()).json(), { error: "timeout" });
});

test("login enforces same origin and rate limits attempts; logout clears the cookie", async () => {
  const h = harness(() => assert.fail("upstream should not be reached"));
  const post = (source) => h.session.POST(new Request(origin + "/api/session", {
    method: "POST", headers: { Origin: source, "Content-Type": "text/plain" }, body: "bad",
  }));
  const cookie = await h.cookie();
  assert.equal((await h.session.GET(request("session", cookie))).status, 200);
  assert.equal((await post("https://another.example")).status, 403);
  for (let i = 0; i < 11; i++) assert.equal((await post(origin)).status, 401);
  assert.equal((await post(origin)).status, 429);
  const logout = await h.session.DELETE(new Request(origin + "/api/session", {
    method: "DELETE", headers: { Origin: origin },
  }));
  assert.match(logout.headers.get("set-cookie"), /Max-Age=0; Secure$/);
});
