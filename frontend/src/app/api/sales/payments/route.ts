import { methodNotAllowed, retailGet } from "@/lib/server/retail-proxy";

export const GET = retailGet("/sales/payments");
export const HEAD = methodNotAllowed;
