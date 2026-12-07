"use client";

import { useQuery } from "@tanstack/react-query";
import { fetchSalesSummary } from "@/lib/sales-api";
import type { SalesFilters } from "@/types/sales";

export function useSalesSummary(filters: SalesFilters) {
  const invalidRange = Boolean(
    filters.startDate && filters.endDate && filters.startDate > filters.endDate
  );

  return useQuery({
    queryKey: ["sales-summary", filters],
    enabled: !invalidRange,
    queryFn: ({ signal }) => fetchSalesSummary(filters, signal),
  });
}
