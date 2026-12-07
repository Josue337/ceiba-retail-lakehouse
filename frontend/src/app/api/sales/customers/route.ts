import { methodNotAllowed, retailGet } from "@/lib/server/retail-proxy";

export const GET = retailGet("/sales/customers");
export const HEAD = methodNotAllowed;
