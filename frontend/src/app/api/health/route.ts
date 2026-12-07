import { methodNotAllowed, retailGet } from "@/lib/server/retail-proxy";

export const GET = retailGet("/health");
export const HEAD = methodNotAllowed;
