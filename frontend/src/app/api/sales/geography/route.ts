import { methodNotAllowed, retailGet } from "@/lib/server/retail-proxy";

export const GET = retailGet("/sales/geography");
export const HEAD = methodNotAllowed;
