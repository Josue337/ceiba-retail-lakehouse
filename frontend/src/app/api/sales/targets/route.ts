import { methodNotAllowed, retailGet } from "@/lib/server/retail-proxy";

export const GET = retailGet("/sales/targets");
export const HEAD = methodNotAllowed;
