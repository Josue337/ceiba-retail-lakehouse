"use client";

import {
  createContext,
  useContext,
  useState,
  type ReactNode,
} from "react";

import {
  QueryCache,
  QueryClient,
  QueryClientProvider,
} from "@tanstack/react-query";

import DashboardSession, { sessionQueryKey } from "./dashboard-session";
import { DashboardApiError } from "@/lib/dashboard-api";
import { defaultFilters } from "@/lib/dashboard-config";
import type { SalesFilters } from "@/types/sales";

interface DashboardContextValue {
  filters: SalesFilters;
  setFilters: (filters: SalesFilters) => void;
}

const DashboardContext =
  createContext<DashboardContextValue | null>(null);

export function DashboardProvider({
  children,
}: {
  children: ReactNode;
}) {
  const [filters, setFilters] = useState<SalesFilters>({
    ...defaultFilters,
  });

  const [queryClient] = useState(() => {
    const client = new QueryClient({
      queryCache: new QueryCache({
        onError: (error, query) => {
          if (query.queryKey[0] === "dashboard" &&
              error instanceof DashboardApiError && error.status === 401) {
            void client.invalidateQueries({ queryKey: sessionQueryKey });
          }
        },
      }),
      defaultOptions: {
        queries: {
          staleTime: 30000,
          retry: false,
          refetchOnWindowFocus: false,
          networkMode: "always",
        },
      },
    });
    return client;
  });

  return (
    <QueryClientProvider client={queryClient}>
      <DashboardContext.Provider
        value={{ filters, setFilters }}
      >
        <DashboardSession>{children}</DashboardSession>
      </DashboardContext.Provider>
    </QueryClientProvider>
  );
}

export function useDashboard() {
  const context = useContext(DashboardContext);

  if (!context) {
    throw new Error("DashboardProvider is required");
  }

  return context;
}
