"use client";

import { useQuery } from "@tanstack/react-query";

import type {
  SalesFilters,
  TemporalAnalytics,
} from "@/types/sales";

function isRecord(
  value: unknown
): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function validMetric(value: unknown): boolean {
  return (
    isRecord(value) &&
    typeof value.sales === "number" &&
    Number.isFinite(value.sales) &&
    typeof value.invoiceCount === "number" &&
    Number.isSafeInteger(value.invoiceCount) &&
    value.invoiceCount >= 0
  );
}

function validHour(value: unknown): boolean {
  return (
    typeof value === "number" &&
    Number.isInteger(value) &&
    value >= 0 &&
    value <= 23
  );
}

function isTemporalAnalytics(
  value: unknown
): value is TemporalAnalytics {
  if (!isRecord(value)) return false;

  return (
    Array.isArray(value.daily) &&
    value.daily.every(
      (item) =>
        validMetric(item) &&
        typeof item.date === "string" &&
        /^\d{4}-\d{2}-\d{2}$/.test(item.date)
    ) &&
    Array.isArray(value.monthly) &&
    value.monthly.every(
      (item) =>
        validMetric(item) &&
        typeof item.month === "string" &&
        /^\d{4}-\d{2}$/.test(item.month)
    ) &&
    Array.isArray(value.hourly) &&
    value.hourly.every(
      (item) =>
        validMetric(item) && validHour(item.hour)
    ) &&
    Array.isArray(value.heatmap) &&
    value.heatmap.every(
      (item) =>
        validMetric(item) &&
        validHour(item.hour) &&
        Number.isInteger(item.weekday) &&
        item.weekday >= 1 &&
        item.weekday <= 7
    )
  );
}

export function useTemporalAnalytics(
  filters: SalesFilters
) {
  const invalidRange = Boolean(
    filters.startDate &&
    filters.endDate &&
    filters.startDate > filters.endDate
  );

  const query = useQuery({
    queryKey: ["sales-temporal", filters],

    enabled: !invalidRange,

    queryFn: async ({ signal }) => {
      const params = new URLSearchParams();

      for (const [key, value] of Object.entries(filters)) {
        if (value && value !== "all") {
          params.set(key, value);
        }
      }

      const response = await fetch(
        `/api/sales/temporal?${params.toString()}`,
        {
          signal,
          cache: "no-store",
        }
      );

      if (!response.ok) {
        throw new Error(
          "No fue posible consultar el análisis temporal."
        );
      }

      const data: unknown = await response.json();

      if (!isTemporalAnalytics(data)) {
        throw new Error("Respuesta temporal inválida.");
      }

      return data;
    },
  });

  return { ...query, invalidRange };
}
