"use client";

import { useEffect, useState } from "react";
import { fetchSalesSummary } from "@/lib/sales-api";
import type {
  SalesFilters,
  SalesIndicators,
} from "@/types/sales";

interface SummaryState {
  key: string;
  data: SalesIndicators | null;
  error: string | null;
}

export function useSalesSummary(filters: SalesFilters) {
  const { startDate, endDate, city, storeId } = filters;

  const key = JSON.stringify([
    startDate,
    endDate,
    city,
    storeId,
  ]);

  const [state, setState] = useState<SummaryState | null>(
    null
  );

  useEffect(() => {
    const controller = new AbortController();

    fetchSalesSummary(
      { startDate, endDate, city, storeId },
      controller.signal
    )
      .then((data) => {
        if (!controller.signal.aborted) {
          setState({ key, data, error: null });
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setState({
            key,
            data: null,
            error: "No fue posible consultar los indicadores.",
          });
        }
      });

    return () => controller.abort();
  }, [key, startDate, endDate, city, storeId]);

  const current = state?.key === key ? state : null;

  return {
    indicators: current?.data ?? null,
    error: current?.error ?? null,
    loading: current === null,
  };
}
