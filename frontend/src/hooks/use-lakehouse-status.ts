"use client";

import { useQuery } from "@tanstack/react-query";

import type { LakehouseStatus } from "@/types/lakehouse";

function record(
  value: unknown
): value is Record<string, unknown> {
  return typeof value === "object" &&
    value !== null &&
    !Array.isArray(value);
}

function count(value: unknown): value is number {
  return typeof value === "number" &&
    Number.isSafeInteger(value) &&
    value >= 0;
}

function integer(value: unknown): boolean {
  return typeof value === "number" &&
    Number.isSafeInteger(value);
}

function timestamp(value: unknown): boolean {
  return typeof value === "string" &&
    Number.isFinite(Date.parse(value));
}

function publication(value: unknown): boolean {
  return record(value) &&
    typeof value.executionId === "string" &&
    timestamp(value.publishedAt);
}

function validStatus(
  value: unknown
): value is LakehouseStatus {
  if (
    !record(value) ||
    !record(value.summary) ||
    !timestamp(value.checkedAt)
  ) {
    return false;
  }

  const summary = value.summary;

  return (
    [
      "dimensionCount",
      "factCount",
      "tableCount",
      "totalRows",
      "dimensionRows",
      "factRows",
      "matchingTables",
      "mismatchedTables",
      "unverifiedTables",
      "publicationCount",
    ].every((key) => count(summary[key])) &&

    Array.isArray(value.inventory) &&
    value.inventory.every(
      (item: unknown) =>
        record(item) &&
        typeof item.tableName === "string" &&
        (
          item.tableType === "dimension" ||
          item.tableType === "fact"
        ) &&
        count(item.rowCount) &&
        (
          item.publishedRows === null ||
          count(item.publishedRows)
        ) &&
        (
          item.difference === null ||
          integer(item.difference)
        ) &&
        (
          item.matchesPublication === null ||
          typeof item.matchesPublication === "boolean"
        )
    ) &&

    (
      value.latestPublication === null ||
      publication(value.latestPublication)
    ) &&

    Array.isArray(value.publications) &&
    value.publications.every(
      (item: unknown) =>
        record(item) &&
        publication(item) &&
        record(item.rowCounts) &&
        Object.values(item.rowCounts).every(count)
    ) &&

    Array.isArray(value.approvedSalesStates) &&
    value.approvedSalesStates.every(
      (item: unknown) => typeof item === "string"
    )
  );
}

export function useLakehouseStatus() {
  return useQuery({
    queryKey: ["lakehouse-status"],
    staleTime: 60000,
    refetchOnWindowFocus: false,
    refetchInterval: false,

    queryFn: async ({ signal }) => {
      const response = await fetch(
        "/api/lakehouse/status",
        {
          signal,
          cache: "no-store",
        }
      );

      if (!response.ok) {
        throw new Error(
          "No fue posible consultar el Lakehouse."
        );
      }

      const data: unknown = await response.json();

      if (!validStatus(data)) {
        throw new Error(
          "Respuesta de monitoreo inválida."
        );
      }

      return data;
    },
  });
}
