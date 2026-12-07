"use client";

import { queryOptions, useQuery } from "@tanstack/react-query";
import { fetchDashboardData } from "@/lib/dashboard-api";

import type {
  DashboardCatalog,
} from "@/types/dashboard-catalog";

function record(
  value: unknown
): value is Record<string, unknown> {
  return typeof value === "object" &&
    value !== null &&
    !Array.isArray(value);
}

function validCatalog(
  value: unknown
): value is DashboardCatalog {
  return record(value) &&
    Array.isArray(value.cities) &&
    value.cities.every(
      (city: unknown) =>
        typeof city === "string" &&
        city.trim().length > 0
    ) &&
    Array.isArray(value.stores) &&
    value.stores.every(
      (store: unknown) =>
        record(store) &&
        typeof store.id === "string" &&
        store.id.trim().length > 0 &&
        typeof store.name === "string" &&
        store.name.trim().length > 0 &&
        (
          store.city === null ||
          typeof store.city === "string"
        )
    );
}

export function dashboardCatalogOptions() {
  return queryOptions({
    queryKey: ["dashboard", "dashboard-catalog"],
    staleTime: 300000,
    refetchOnWindowFocus: false,

    queryFn: async ({ signal }) => {
      const data = await fetchDashboardData("/api/sales/filters", signal);

      if (!validCatalog(data)) {
        throw new Error("Catálogo inválido.");
      }

      return data;
    },
  });
}

export function useDashboardCatalog() {
  return useQuery(dashboardCatalogOptions());
}
