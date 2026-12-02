"use client";

import { useQuery } from "@tanstack/react-query";

import type {
  SalesFilters,
  GeographicAnalytics,
  StoreAnalytics,
} from "@/types/sales";

function finite(value: unknown): value is number {
  return typeof value === "number" &&
    Number.isFinite(value);
}

function optionalNumber(value: unknown): boolean {
  return value === null || finite(value);
}

function optionalText(value: unknown): boolean {
  return value === null || typeof value === "string";
}

function isStore(value: unknown): value is StoreAnalytics {
  if (typeof value !== "object" || value === null) {
    return false;
  }

  const row = value as Record<string, unknown>;

  return (
    typeof row.storeId === "string" &&
    typeof row.storeName === "string" &&
    typeof row.municipalityCode === "string" &&
    /^\d{5}$/.test(row.municipalityCode) &&
    typeof row.storeFormat === "string" &&
    optionalText(row.city) &&
    optionalText(row.department) &&
    optionalText(row.region) &&
    optionalNumber(row.latitude) &&
    optionalNumber(row.longitude) &&
    optionalNumber(row.areaM2) &&
    optionalNumber(row.salesPerM2) &&
    finite(row.sales) &&
    finite(row.averageTicket) &&
    finite(row.invoiceCount) &&
    Number.isSafeInteger(row.invoiceCount) &&
    row.invoiceCount >= 0
  );
}

function isGeographicAnalytics(
  value: unknown
): value is GeographicAnalytics {
  if (typeof value !== "object" || value === null) {
    return false;
  }

  const row = value as Record<string, unknown>;

  return Array.isArray(row.stores) &&
    row.stores.every(isStore);
}

export function useGeographicAnalytics(
  filters: SalesFilters
) {
  const invalidRange = Boolean(
    filters.startDate &&
    filters.endDate &&
    filters.startDate > filters.endDate
  );

  const query = useQuery({
    queryKey: ["sales-geography", filters],
    enabled: !invalidRange,

    queryFn: async ({ signal }) => {
      const params = new URLSearchParams();

      for (const [key, value] of Object.entries(filters)) {
        if (value && value !== "all") {
          params.set(key, value);
        }
      }

      const response = await fetch(
        `/api/sales/geography?${params.toString()}`,
        {
          signal,
          cache: "no-store",
        }
      );

      if (!response.ok) {
        throw new Error(
          "No fue posible consultar el análisis geográfico."
        );
      }

      const data: unknown = await response.json();

      if (!isGeographicAnalytics(data)) {
        throw new Error("Respuesta geográfica inválida.");
      }

      return data;
    },
  });

  return { ...query, invalidRange };
}
