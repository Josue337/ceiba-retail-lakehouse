import { createHash, timingSafeEqual } from "node:crypto";
import { fixedWindow, privateJson, sessionConfig, sessionCookie, sessionId } from "@/lib/server/session";

const allowAttempt = fixedWindow(12);

export async function GET(request: Request) {
  const config = sessionConfig();
  if (!config) return privateJson({ error: "configuration" }, 503);
  if (!sessionId(request, config.key)) return privateJson({ error: "session" }, 401);
  return privateJson({ authenticated: true });
}

export async function POST(request: Request) {
  const config = sessionConfig();
  if (!config) return privateJson({ error: "configuration" }, 503);
  if (request.headers.get("origin") !== config.origin) return privateJson({ error: "origin" }, 403);
  if (request.headers.get("content-type") !== "text/plain") return privateJson({ error: "invalid_request" }, 400);
  if (!allowAttempt()) return privateJson({ error: "rate_limit" }, 429, { "Retry-After": "60" });
  const reader = request.body?.getReader();
  if (!reader) return privateJson({ error: "invalid_request" }, 400);
  const chunks: Uint8Array[] = [];
  let size = 0;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      size += value.byteLength;
      if (size > 64) {
        void reader.cancel().catch(() => {});
        return privateJson({ error: "invalid_request" }, 400);
      }
      chunks.push(value);
    }
  } catch {
    return privateJson({ error: "invalid_request" }, 400);
  }
  const code = Buffer.concat(chunks);
  if (!/^[a-f0-9]{64}$/.test(code.toString("utf8")) ||
    !timingSafeEqual(createHash("sha256").update(code).digest(), Buffer.from(config.digest, "hex"))) {
    return privateJson({ error: "invalid_code" }, 401);
  }
  return privateJson({ authenticated: true }, 200, { "Set-Cookie": sessionCookie(config.key) });
}

export async function DELETE(request: Request) {
  const config = sessionConfig();
  if (!config) return privateJson({ error: "configuration" }, 503);
  if (request.headers.get("origin") !== config.origin) return privateJson({ error: "origin" }, 403);
  return privateJson({ authenticated: false }, 200, { "Set-Cookie": sessionCookie(config.key, true) });
}
