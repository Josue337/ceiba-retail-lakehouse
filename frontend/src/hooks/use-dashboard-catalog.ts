"use client";

import { useQuery } from "@tanstack/react-query";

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

export function useDashboardCatalog() {
  return useQuery({
    queryKey: ["dashboard-catalog"],
    staleTime: 300000,
    refetchOnWindowFocus: false,

    queryFn: async ({ signal }) => {
      const response = await fetch(
        "/api/sales/filters",
        {
          signal,
          cache: "no-store",
        }
      );

      if (!response.ok) {
        throw new Error(
          "No fue posible consultar el catálogo."
        );
      }

      const data: unknown = await response.json();

      if (!validCatalog(data)) {
        throw new Error("Catálogo inválido.");
      }

      return data;
    },
  });
}
