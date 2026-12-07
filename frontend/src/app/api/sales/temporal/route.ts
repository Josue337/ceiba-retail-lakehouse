import { methodNotAllowed, retailGet } from "@/lib/server/retail-proxy";

export const GET = retailGet("/sales/temporal");
export const HEAD = methodNotAllowed;
