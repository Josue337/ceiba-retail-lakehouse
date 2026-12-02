"use client";

import { useQuery } from "@tanstack/react-query";

import type {
  ProductAnalytics,
  SalesFilters,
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

function nullableText(value: unknown): boolean {
  return value === null ||
    typeof value === "string";
}

function validGroup(value: unknown): boolean {
  return record(value) &&
    finite(value.sales) &&
    count(value.productCount) &&
    count(value.invoiceCount);
}

function validAnalytics(
  value: unknown
): value is ProductAnalytics {
  if (!record(value) || !record(value.summary)) {
    return false;
  }

  const summary = value.summary;

  return (
    finite(summary.sales) &&
    count(summary.invoiceCount) &&
    count(summary.productCount) &&
    finite(summary.units) &&
    finite(summary.unitsPerTicket) &&
    finite(summary.privateLabelSales) &&
    (
      summary.privateLabelShare === null ||
      finite(summary.privateLabelShare)
    ) &&

    Array.isArray(value.categories) &&
    value.categories.every(
      (item: unknown) =>
        record(item) &&
        validGroup(item) &&
        nullableText(item.categoryCode) &&
        typeof item.category === "string"
    ) &&

    Array.isArray(value.brands) &&
    value.brands.every(
      (item: unknown) =>
        record(item) &&
        validGroup(item) &&
        nullableText(item.brandCode) &&
        typeof item.brand === "string"
    ) &&

    Array.isArray(value.products) &&
    value.products.every(
      (item: unknown) =>
        record(item) &&
        typeof item.sku === "string" &&
        typeof item.productName === "string" &&
        nullableText(item.category) &&
        nullableText(item.brand) &&
        nullableText(item.unitOfMeasure) &&
        (
          item.isPrivateLabel === null ||
          typeof item.isPrivateLabel === "boolean"
        ) &&
        finite(item.quantity) &&
        finite(item.sales) &&
        count(item.invoiceCount)
    ) &&

    Array.isArray(value.quantities) &&
    value.quantities.every(
      (item: unknown) =>
        record(item) &&
        nullableText(item.unitOfMeasure) &&
        finite(item.quantity)
    ) &&

    Array.isArray(value.privateLabels) &&
    value.privateLabels.every(
      (item: unknown) =>
        record(item) &&
        typeof item.segment === "string" &&
        ["private", "other", "unknown"].includes(
          item.segment
        ) &&
        finite(item.sales) &&
        count(item.productCount)
    )
  );
}

export function useProductAnalytics(
  filters: SalesFilters
) {
  const invalidRange = Boolean(
    filters.startDate &&
    filters.endDate &&
    filters.startDate > filters.endDate
  );

  const query = useQuery({
    queryKey: ["product-analytics", filters],
    enabled: !invalidRange,

    queryFn: async ({ signal }) => {
      const params = new URLSearchParams();

      for (const [key, value] of Object.entries(filters)) {
        if (value && value !== "all") {
          params.set(key, value);
        }
      }

      const response = await fetch(
        `/api/sales/products?${params.toString()}`,
        {
          signal,
          cache: "no-store",
        }
      );

      if (!response.ok) {
        throw new Error(
          "No fue posible consultar los productos."
        );
      }

      const data: unknown = await response.json();

      if (!validAnalytics(data)) {
        throw new Error(
          "Respuesta de productos inválida."
        );
      }

      return data;
    },
  });

  return { ...query, invalidRange };
}
