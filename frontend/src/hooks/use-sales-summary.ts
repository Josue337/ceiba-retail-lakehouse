"use client";

import { queryOptions, useQuery } from "@tanstack/react-query";
import { fetchSalesSummary } from "@/lib/sales-api";
import type { SalesFilters } from "@/types/sales";

export function salesSummaryOptions(filters: SalesFilters) {
  return queryOptions({
    queryKey: ["dashboard", "sales-summary", filters],
    queryFn: ({ signal }) => fetchSalesSummary(filters, signal),
  });
}

export function useSalesSummary(filters: SalesFilters) {
  const invalidRange = Boolean(
    filters.startDate && filters.endDate && filters.startDate > filters.endDate
  );

  const query = useQuery({ ...salesSummaryOptions(filters), enabled: !invalidRange });
  return query;
}
