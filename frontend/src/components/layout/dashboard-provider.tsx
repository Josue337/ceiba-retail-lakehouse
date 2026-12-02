"use client";

import {
  createContext,
  useContext,
  useState,
  type ReactNode,
} from "react";

import {
  QueryClient,
  QueryClientProvider,
} from "@tanstack/react-query";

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

  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            staleTime: 30000,
            retry: 1,
            refetchOnWindowFocus: false,
          },
        },
      })
  );

  return (
    <QueryClientProvider client={queryClient}>
      <DashboardContext.Provider
        value={{ filters, setFilters }}
      >
        {children}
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
