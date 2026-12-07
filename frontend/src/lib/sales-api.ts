import { fetchDashboardData } from "@/lib/dashboard-api";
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
  const data = await fetchDashboardData("/api/sales/summary", signal, filters);

  if (!isSalesIndicators(data)) {
    throw new Error("Respuesta de ventas inválida");
  }

  return data;
}
