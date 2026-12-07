"use client";

import { queryOptions, useQuery } from "@tanstack/react-query";
import { fetchDashboardData } from "@/lib/dashboard-api";

import type {
  SalesFilters,
  CustomerAnalytics,
} from "@/types/sales";

function isRecord(
  value: unknown
): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function finite(value: unknown): value is number {
  return typeof value === "number" &&
    Number.isFinite(value);
}

function count(value: unknown): value is number {
  return finite(value) &&
    Number.isSafeInteger(value) &&
    value >= 0;
}

function validMetric(value: unknown): boolean {
  return isRecord(value) &&
    count(value.customerCount) &&
    count(value.invoiceCount) &&
    finite(value.sales);
}

function isCustomerAnalytics(
  value: unknown
): value is CustomerAnalytics {
  if (!isRecord(value)) {
    return false;
  }

  const summary = value.summary;

  if (
    !isRecord(summary) ||
    !validMetric(summary) ||
    !count(summary.customerCount) ||
    !count(summary.recurrentCount) ||
    summary.recurrentCount > summary.customerCount ||
    !finite(summary.recurrenceRate) ||
    summary.recurrenceRate < 0 ||
    summary.recurrenceRate > 100 ||
    !finite(summary.averageFrequency) ||
    summary.averageFrequency < 0 ||
    !finite(summary.averageTicket) ||
    !finite(summary.averageSpend)
  ) {
    return false;
  }

  return (
    Array.isArray(value.frequency) &&
    value.frequency.every(
      (item: unknown) =>
        isRecord(item) &&
        validMetric(item) &&
        typeof item.segment === "string" &&
        ["1", "2-3", "4-6", "7+"].includes(item.segment)
    ) &&
    Array.isArray(value.monthly) &&
    value.monthly.every(
      (item: unknown) =>
        isRecord(item) &&
        validMetric(item) &&
        typeof item.month === "string" &&
        /^\d{4}-(0[1-9]|1[0-2])$/.test(item.month)
    ) &&
    Array.isArray(value.cities) &&
    value.cities.every(
      (item: unknown) =>
        isRecord(item) &&
        validMetric(item) &&
        typeof item.city === "string"
    )
  );
}

export function customerAnalyticsOptions(filters: SalesFilters) {
  return queryOptions({
    queryKey: ["dashboard", "customer-analytics", filters],

    queryFn: async ({ signal }) => {
      const data = await fetchDashboardData("/api/sales/customers", signal, filters);

      if (!isCustomerAnalytics(data)) {
        throw new Error(
          "Respuesta de clientes inválida."
        );
      }

      return data;
    },
  });
}

export function useCustomerAnalytics(filters: SalesFilters) {
  const invalidRange = Boolean(
    filters.startDate &&
    filters.endDate &&
    filters.startDate > filters.endDate
  );

  const query = useQuery({ ...customerAnalyticsOptions(filters), enabled: !invalidRange });
  return { ...query, invalidRange };
}
