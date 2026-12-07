import "server-only";
import { fromNodeProviderChain } from "@aws-sdk/credential-providers";
import { SignatureV4 } from "@smithy/signature-v4";
import { Sha256 } from "@aws-crypto/sha256-js";
import { awsCredentialsProvider } from "@vercel/oidc-aws-credentials-provider";
import { fixedWindow, privateJson, sessionConfig, sessionId } from "./session";

const hostname = "y7s7070fsb.execute-api.us-east-2.amazonaws.com";
const region = "us-east-2";
const queryRules = new Map([
  ["/health", "public"],
  ["/sales/summary", "filters"],
  ["/sales/temporal", "filters"],
  ["/sales/geography", "filters"],
  ["/sales/customers", "filters"],
  ["/sales/products", "filters"],
  ["/sales/payments", "filters"],
  ["/sales/targets", "filters"],
  ["/sales/filters", "none"],
  ["/lakehouse/status", "none"],
]);
const supportedFilters = new Set(["startDate", "endDate", "city", "storeId"]);
const allowRequest = fixedWindow(180);
const clientConfig = { region, maxAttempts: 1 };
let standardCredentials: ReturnType<typeof fromNodeProviderChain> | undefined;
type VercelExchange = ReturnType<ReturnType<typeof awsCredentialsProvider>>;
let vercelIdentity: Awaited<VercelExchange> | undefined;
let vercelExchange: VercelExchange | undefined;

async function credentials() {
  if (process.env.VERCEL !== "1") {
    standardCredentials ??= fromNodeProviderChain({ clientConfig });
    return standardCredentials();
  }

  const roleArn = process.env.AWS_ROLE_ARN;
  if (process.env.VERCEL_ENV !== "production" || !roleArn) throw new Error("Missing Vercel role configuration");
  if (vercelIdentity?.expiration && vercelIdentity.expiration.valueOf() > Date.now() + 60_000) {
    return vercelIdentity;
  }
  vercelExchange ??= awsCredentialsProvider({
    roleArn, durationSeconds: 900, clientConfig: { ...clientConfig, requestHandler: { requestTimeout: 12_000 } },
  })()
    .then((identity) => {
      if (!identity.sessionToken || !identity.expiration || identity.expiration.valueOf() <= Date.now()) {
        throw new Error("Invalid Vercel STS credentials");
      }
      vercelIdentity = identity;
      return identity;
    })
    .finally(() => { vercelExchange = undefined; });
  return vercelExchange;
}

function validDate(value: string) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value) || value.startsWith("0000")) return false;
  const date = new Date(value);
  return Number.isFinite(date.valueOf()) && date.toISOString().slice(0, 10) === value;
}

function parseFilters(search: string) {
  if (search.length > 4096 || /%(?![0-9a-f]{2})/i.test(search)) return null;
  const params = new URLSearchParams(search);
  const query: Record<string, string> = {};
  for (const [key, raw] of params) {
    const value = raw.trim();
    if (!supportedFilters.has(key) || Object.hasOwn(query, key) || !value ||
      [...value].length > 100 || /[\u0000\ufffd]/.test(value)) return null;
    if ((key === "startDate" || key === "endDate") && !validDate(raw)) return null;
    query[key] = value;
  }
  if (query.startDate && query.endDate && query.startDate > query.endDate) return null;
  return query;
}

function encode(value: string) {
  return encodeURIComponent(value).replace(/[!'()*]/g, (char) =>
    "%" + char.charCodeAt(0).toString(16).toUpperCase());
}

function deadline<T>(promise: Promise<T>, signal: AbortSignal) {
  signal.throwIfAborted();
  return new Promise<T>((resolve, reject) => {
    const abort = () => reject(signal.reason);
    signal.addEventListener("abort", abort, { once: true });
    void promise.then(resolve, reject).finally(() => signal.removeEventListener("abort", abort));
  });
}

export function methodNotAllowed() {
  return privateJson({ error: "method" }, 405, { Allow: "GET" });
}

export function retailGet(route: string) {
  return async (request: Request) => {
    if (request.method !== "GET") return methodNotAllowed();
    const rule = queryRules.get(route);
    if (!rule) return privateJson({ error: "endpoint_unavailable" }, 404);
    if (rule !== "public") {
      const config = sessionConfig();
      if (!config) return privateJson({ error: "configuration" }, 503);
      if (!sessionId(request, config.key)) return privateJson({ error: "session" }, 401);
      if (!allowRequest()) return privateJson({ error: "rate_limit" }, 429, { "Retry-After": "60" });
    }

    const search = new URL(request.url).search;
    const query = rule === "filters" ? parseFilters(search) : {};
    if (!query || (rule === "none" && search)) return privateJson({ error: "invalid_filters" }, 400);

    const local = process.env.NODE_ENV === "development" && process.env.DASHBOARD_LOCAL_API === "1";
    const path = local ? route : `/dev${route}`;
    const canonicalQuery = Object.keys(query).sort().map((key) =>
      `${encode(key)}=${encode(query[key])}`).join("&");
    const upstream = local ? "http://127.0.0.1:8000" : `https://${hostname}`;
    const url = `${upstream}${path}${canonicalQuery ? "?" + canonicalQuery : ""}`;
    const timeout = AbortSignal.timeout(15000);
    const signal = AbortSignal.any([timeout, request.signal]);
    let headers: Record<string, string> = {};
    if (!local && rule !== "public") {
      try {
        const identity = await deadline(credentials(), signal);
        if ((process.env.NODE_ENV === "production" && !identity.sessionToken) ||
          (identity.expiration && identity.expiration.valueOf() <= Date.now())) {
          return privateJson({ error: "configuration" }, 503);
        }
        const signer = new SignatureV4({ credentials: identity, region, service: "execute-api", sha256: Sha256 });
        const signed = await deadline(signer.sign({
          method: "GET", protocol: "https:", hostname, path, query, headers: { host: hostname },
        }), signal);
        headers = signed.headers;
      } catch {
        return privateJson({ error: timeout.aborted ? "timeout" : "configuration" }, 503);
      }
    }

    try {
      const response = await fetch(url, { headers, cache: "no-store", redirect: "error", signal });
      if (response.status === 200) return privateJson(await response.json());
      void response.body?.cancel().catch(() => {});
      const missingRoute = !local && response.status === 403 &&
        response.headers.get("x-amzn-errortype")?.split(":")[0] === "MissingAuthenticationTokenException";
      if (missingRoute || response.status === 404) return privateJson({ error: "endpoint_unavailable" }, 404);
      if (response.status === 400) return privateJson({ error: "invalid_filters" }, 400);
      if (response.status === 401 || response.status === 403) return privateJson({ error: "upstream_authorization" }, 403);
      if (response.status === 429) return privateJson({ error: "rate_limit" }, 429);
      return privateJson({ error: "upstream_unavailable" }, 503);
    } catch {
      return privateJson({ error: timeout.aborted ? "timeout" : "connectivity" }, 503);
    }
  };
}
