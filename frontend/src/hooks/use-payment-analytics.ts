"use client";

import { useQuery } from "@tanstack/react-query";

import type {
  PaymentAnalytics,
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

function validMethod(value: unknown): boolean {
  return record(value) &&
    typeof value.code === "string" &&
    typeof value.name === "string" &&
    finite(value.amount);
}

function validAnalytics(
  value: unknown
): value is PaymentAnalytics {
  if (
    !record(value) ||
    !record(value.summary) ||
    !record(value.reconciliation)
  ) {
    return false;
  }

  const summary = value.summary;
  const reconciliation = value.reconciliation;

  return (
    finite(summary.totalAmount) &&
    count(summary.paymentCount) &&
    count(summary.methodCount) &&
    count(summary.invoiceCount) &&
    finite(summary.averagePayment) &&
    count(summary.mixedInvoiceCount) &&
    (
      summary.mainMethod === null ||
      validMethod(summary.mainMethod)
    ) &&

    Array.isArray(value.methods) &&
    value.methods.every(
      (item: unknown) =>
        record(item) &&
        validMethod(item) &&
        typeof item.type === "string" &&
        count(item.paymentCount) &&
        count(item.invoiceCount) &&
        finite(item.averagePayment) &&
        (
          item.share === null ||
          finite(item.share)
        )
    ) &&

    Array.isArray(value.monthly) &&
    value.monthly.every(
      (item: unknown) =>
        record(item) &&
        validMethod(item) &&
        typeof item.month === "string" &&
        /^\d{4}-(0[1-9]|1[0-2])$/.test(item.month) &&
        count(item.paymentCount)
    ) &&

    count(reconciliation.invoiceCount) &&
    finite(reconciliation.invoiceAmount) &&
    finite(reconciliation.paymentAmount) &&
    finite(reconciliation.difference) &&
    count(reconciliation.missingPaymentCount) &&
    count(reconciliation.mismatchedInvoiceCount)
  );
}

export function usePaymentAnalytics(
  filters: SalesFilters
) {
  const invalidRange = Boolean(
    filters.startDate &&
    filters.endDate &&
    filters.startDate > filters.endDate
  );

  const query = useQuery({
    queryKey: ["payment-analytics", filters],
    enabled: !invalidRange,

    queryFn: async ({ signal }) => {
      const params = new URLSearchParams();

      for (const [key, value] of Object.entries(filters)) {
        if (value && value !== "all") {
          params.set(key, value);
        }
      }

      const response = await fetch(
        `/api/sales/payments?${params.toString()}`,
        {
          signal,
          cache: "no-store",
        }
      );

      if (!response.ok) {
        throw new Error(
          "No fue posible consultar los pagos."
        );
      }

      const data: unknown = await response.json();

      if (!validAnalytics(data)) {
        throw new Error(
          "Respuesta de pagos inválida."
        );
      }

      return data;
    },
  });

  return { ...query, invalidRange };
}
