import "server-only";
import { createHmac, randomBytes, timingSafeEqual } from "node:crypto";

const production = process.env.NODE_ENV === "production";
const cookieName = production ? "__Host-ceiba-session" : "ceiba-session";
const lifetime = 2 * 60 * 60;

export function sessionConfig() {
  const key = process.env.DASHBOARD_SESSION_KEY ?? "";
  const digest = process.env.DASHBOARD_ACCESS_CODE_SHA256 ?? "";
  const origin = process.env.DASHBOARD_ORIGIN ?? "";
  if (!/^[a-f0-9]{64}$/.test(key) || !/^[a-f0-9]{64}$/.test(digest)) return null;
  try {
    const url = new URL(origin);
    if (url.origin !== origin || (url.protocol !== "https:" &&
      (production || url.protocol !== "http:" || !["localhost", "127.0.0.1"].includes(url.hostname)))) return null;
  } catch {
    return null;
  }
  return { key, digest, origin };
}

function mac(value: string, key: string) {
  return createHmac("sha256", Buffer.from(key, "hex")).update(value).digest("hex");
}

export function sessionId(request: Request, key: string) {
  const cookie = request.headers.get("cookie")?.split(/;\s*/)
    .find((entry) => entry.startsWith(cookieName + "="))?.slice(cookieName.length + 1);
  const match = /^(\d{10})\.([a-f0-9]{32})\.([a-f0-9]{64})$/.exec(cookie ?? "");
  if (!match || Number(match[1]) <= Math.floor(Date.now() / 1000)) return null;
  const expected = mac(`${match[1]}.${match[2]}`, key);
  return timingSafeEqual(Buffer.from(match[3], "hex"), Buffer.from(expected, "hex")) ? match[2] : null;
}

export function sessionCookie(key: string, remove = false) {
  const value = `${Math.floor(Date.now() / 1000) + lifetime}.${randomBytes(16).toString("hex")}`;
  return `${cookieName}=${remove ? "" : `${value}.${mac(value, key)}`}; Path=/; HttpOnly; SameSite=Strict; Max-Age=${remove ? 0 : lifetime}${production ? "; Secure" : ""}`;
}

export function privateJson(body: unknown, status = 200, headers?: Record<string, string>) {
  return Response.json(body, { status, headers: {
    "Cache-Control": "private, no-store",
    "Vary": "Cookie",
    "X-Content-Type-Options": "nosniff",
    ...headers,
  } });
}

export function fixedWindow(limit: number) {
  let window = -1;
  let used = 0;
  return () => {
    const current = Math.floor(Date.now() / 60000);
    if (current !== window) {
      window = current;
      used = 0;
    }
    if (used >= limit) return false;
    used++;
    return true;
  };
}
