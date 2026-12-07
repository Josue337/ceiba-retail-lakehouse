import { methodNotAllowed, retailGet } from "@/lib/server/retail-proxy";

export const GET = retailGet("/lakehouse/status");
export const HEAD = methodNotAllowed;
