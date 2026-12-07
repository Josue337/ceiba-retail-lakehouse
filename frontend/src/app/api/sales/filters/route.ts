import { methodNotAllowed, retailGet } from "@/lib/server/retail-proxy";

export const GET = retailGet("/sales/filters");
export const HEAD = methodNotAllowed;
