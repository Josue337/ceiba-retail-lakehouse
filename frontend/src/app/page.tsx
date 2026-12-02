"use client";

import { useMemo, useState } from "react";
import Sidebar from "@/components/layout/sidebar";
import MobileNavigation from "@/components/layout/mobile-navigation";

import DashboardFilters from "@/components/dashboard/dashboard-filters";
import KpiCard from "@/components/dashboard/kpi-card";
import SalesCharts from "@/components/dashboard/sales-charts";

import { useTheme } from "@/hooks/use-theme";
import { useSalesSummary } from "@/hooks/use-sales-summary";
import { mockSales, defaultFilters } from "@/data/mock-sales";

import {
  filterSales,
  calculateSalesTrend,
  calculateCitySales,
} from "@/lib/sales-analytics";

import type { SalesFilters } from "@/types/sales";

const currency = new Intl.NumberFormat("es-CO", {
  style: "currency",
  currency: "COP",
  maximumFractionDigits: 0,
});

const number = new Intl.NumberFormat("es-CO");

export default function Home() {
  const { theme, colors, toggleTheme } = useTheme();

  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);

  const [filters, setFilters] = useState<SalesFilters>({
    ...defaultFilters,
  });

  const filteredSales = useMemo(
    () => filterSales(mockSales, filters),
    [filters]
  );

  const { indicators, loading, error } =
    useSalesSummary(filters);

  const salesTrend = useMemo(
    () => calculateSalesTrend(filteredSales, filters),
    [filteredSales, filters]
  );

  const citySales = useMemo(
    () => calculateCitySales(filteredSales),
    [filteredSales]
  );

  const cards = [
    {
      title: "Ventas totales",
      value: indicators ? currency.format(indicators.totalSales) : "—",
      color: colors.green,
    },
    {
      title: "Facturas",
      value: indicators ? number.format(indicators.invoiceCount) : "—",
      color: colors.blue,
    },
    {
      title: "Ticket promedio",
      value: indicators ? currency.format(indicators.averageTicket) : "—",
      color: colors.accent,
    },
    {
      title: "Clientes únicos",
      value: indicators ? number.format(indicators.customerCount) : "—",
      color: colors.purple,
    },
  ];

  return (
    <main
      className="flex min-h-screen transition-colors duration-300"
      style={{
        backgroundColor: colors.background,
        color: colors.text,
        colorScheme: theme,
      }}
    >
      <Sidebar
        colors={colors}
        collapsed={sidebarCollapsed}
        onToggle={() => setSidebarCollapsed((previous) => !previous)}
      />

      <div className="min-w-0 flex-1">
      <header
        className="relative z-20 border-b px-4 py-5 sm:px-6"
        style={{
          backgroundColor: colors.panel,
          borderColor: colors.border,
        }}
      >
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3">
          <MobileNavigation colors={colors} />
          <div>
            <h1
              className="text-xl font-bold tracking-wider sm:text-2xl"
              style={{ color: colors.accent }}
            >
              Panel de análisis
            </h1>
            <p className="mt-1 text-sm">
              Inteligencia comercial
            </p>
          </div>

          <button
            type="button"
            onClick={toggleTheme}
            className="cursor-pointer rounded-lg border px-4 py-2 text-sm"
            style={{
              borderColor: colors.border,
              color: colors.accent,
            }}
          >
            {theme === "dark"
              ? "☀ Modo claro"
              : "☾ Modo oscuro"}
          </button>
        </div>
      </header>

      <section className="mx-auto max-w-7xl p-4 sm:p-6">
        <p
          className="mb-3 text-sm"
          style={{ color: colors.accent }}
        >
          Dashboard / Vista general
        </p>

        <h2
          className="text-3xl font-bold"
          style={{ color: colors.heading }}
        >
          Resumen comercial
        </h2>

        <p className="mt-2 text-sm">
          Prototipo académico | Indicadores desde API | COP
        </p>

        <DashboardFilters
          filters={filters}
          onChange={setFilters}
          colors={colors}
        />

        <p className="mt-6 text-sm" aria-live="polite">
          {loading
            ? "Consultando indicadores..."
            : error
              ? error
              : `${number.format(indicators?.invoiceCount ?? 0)} ${indicators?.invoiceCount === 1 ? "factura encontrada" : "facturas encontradas"}`}
        </p>

        <div className="mt-4 grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-4">
          {cards.map((card) => (
            <KpiCard
              key={card.title}
              title={card.title}
              value={card.value}
              color={card.color}
              background={colors.panel}
              border={colors.border}
            />
          ))}
        </div>

        <p className="mt-8 text-sm font-semibold">
          Gráficas de demostración — datos simulados,
          independientes de los indicadores de la API.
        </p>

        <SalesCharts
          trend={salesTrend}
          citySales={citySales}
          colors={colors}
        />

        <footer
          className="mt-10 border-t py-6 text-center text-sm"
          style={{ borderColor: colors.border }}
        >
          Ceiba Retail Lakehouse | Proyecto académico 2026
        </footer>
      </section>
      </div>
    </main>
  );
}
