import { methodNotAllowed, retailGet } from "@/lib/server/retail-proxy";

export const GET = retailGet("/sales/products");
export const HEAD = methodNotAllowed;
