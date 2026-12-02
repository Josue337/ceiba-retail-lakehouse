import type {
  SalesFilters,
  SalesIndicators,
} from "@/types/sales";

function isSalesIndicators(
  value: unknown
): value is SalesIndicators {
  if (typeof value !== "object" || value === null) {
    return false;
  }

  const data = value as Record<string, unknown>;

  return [
    "totalSales",
    "invoiceCount",
    "averageTicket",
    "customerCount",
  ].every(
    (key) =>
      typeof data[key] === "number" &&
      Number.isFinite(data[key])
  );
}

export async function fetchSalesSummary(
  filters: SalesFilters,
  signal: AbortSignal
): Promise<SalesIndicators> {
  const params = new URLSearchParams();

  for (const [key, value] of Object.entries(filters)) {
    if (value && value !== "all") {
      params.set(key, value);
    }
  }

  const response = await fetch(
    `/api/sales/summary?${params.toString()}`,
    {
      signal,
      cache: "no-store",
    }
  );

  if (!response.ok) {
    throw new Error("No fue posible consultar las ventas");
  }

  const data: unknown = await response.json();

  if (!isSalesIndicators(data)) {
    throw new Error("Respuesta de ventas inválida");
  }

  return data;
}
