"use client";

import { useQuery } from "@tanstack/react-query";

import type {
  SalesFilters,
  TargetAnalytics,
} from "@/types/sales";

function record(
  value: unknown
): value is Record<string, unknown> {
  return typeof value === "object" &&
    value !== null &&
    !Array.isArray(value);
}

function finite(value: unknown): value is number {
  return typeof value === "number" &&
    Number.isFinite(value);
}

function count(value: unknown): boolean {
  return finite(value) &&
    Number.isSafeInteger(value) &&
    value >= 0;
}

function nullableNumber(value: unknown): boolean {
  return value === null || finite(value);
}

function nullableText(value: unknown): boolean {
  return value === null || typeof value === "string";
}

function month(value: unknown): boolean {
  return typeof value === "string" &&
    /^\d{4}-(0[1-9]|1[0-2])$/.test(value);
}

function status(value: unknown): boolean {
  return value === "achieved" ||
    value === "below_target" ||
    value === "no_target" ||
    value === "partial_period";
}

function validStore(value: unknown): boolean {
  return record(value) &&
    typeof value.storeId === "string" &&
    typeof value.storeName === "string" &&
    nullableText(value.city);
}

function validAnalytics(
  value: unknown
): value is TargetAnalytics {
  if (
    !record(value) ||
    !record(value.summary) ||
    !record(value.scope)
  ) {
    return false;
  }

  const summary = value.summary;
  const scope = value.scope;

  return (
    [
      "totalTarget",
      "comparableSales",
      "totalSales",
      "salesWithoutTarget",
    ].every((key) => finite(summary[key])) &&

    [
      "storeCount",
      "achievedStoreCount",
      "belowTargetStoreCount",
      "noTargetStoreCount",
      "partialStoreCount",
      "comparableStoreMonths",
      "missingTargetStoreMonths",
      "partialStoreMonths",
    ].every((key) => count(summary[key])) &&

    nullableNumber(summary.achievement) &&
    nullableNumber(summary.gap) &&

    nullableText(scope.startDate) &&
    nullableText(scope.endDate) &&
    scope.completeMonthsOnly === true &&
    typeof scope.hasPartialMonths === "boolean" &&
    scope.targetProration === false &&

    Array.isArray(value.monthly) &&
    value.monthly.every(
      (item: unknown) =>
        record(item) &&
        month(item.month) &&
        nullableNumber(item.target) &&
        finite(item.comparableSales) &&
        finite(item.totalSales) &&
        count(item.comparableStores) &&
        count(item.missingTargetStores) &&
        typeof item.partialMonth === "boolean" &&
        nullableNumber(item.achievement)
    ) &&

    Array.isArray(value.stores) &&
    value.stores.every(
      (item: unknown) =>
        record(item) &&
        validStore(item) &&
        nullableNumber(item.target) &&
        finite(item.comparableSales) &&
        finite(item.totalSales) &&
        count(item.invoiceCount) &&
        count(item.comparableMonths) &&
        count(item.missingTargetMonths) &&
        count(item.partialMonths) &&
        nullableNumber(item.achievement) &&
        nullableNumber(item.gap) &&
        status(item.status)
    ) &&

    Array.isArray(value.details) &&
    value.details.every(
      (item: unknown) =>
        record(item) &&
        validStore(item) &&
        month(item.month) &&
        nullableNumber(item.target) &&
        finite(item.sales) &&
        count(item.invoiceCount) &&
        typeof item.validTarget === "boolean" &&
        typeof item.partialMonth === "boolean" &&
        typeof item.comparable === "boolean" &&
        nullableNumber(item.achievement) &&
        nullableNumber(item.gap) &&
        status(item.status)
    )
  );
}

export function useTargetAnalytics(
  filters: SalesFilters
) {
  const invalidRange = Boolean(
    filters.startDate &&
    filters.endDate &&
    filters.startDate > filters.endDate
  );

  const query = useQuery({
    queryKey: ["target-analytics", filters],
    enabled: !invalidRange,

    queryFn: async ({ signal }) => {
      const params = new URLSearchParams();

      for (const [key, value] of Object.entries(filters)) {
        if (value && value !== "all") {
          params.set(key, value);
        }
      }

      const response = await fetch(
        `/api/sales/targets?${params.toString()}`,
        {
          signal,
          cache: "no-store",
        }
      );

      if (!response.ok) {
        throw new Error(
          "No fue posible consultar las metas."
        );
      }

      const data: unknown = await response.json();

      if (!validAnalytics(data)) {
        throw new Error(
          "Respuesta de metas inválida."
        );
      }

      return data;
    },
  });

  return { ...query, invalidRange };
}
