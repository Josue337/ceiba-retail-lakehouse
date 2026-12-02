"use client";

import { useMemo } from "react";
import Link from "next/link";

import {
  ArrowUpRight,
  ChartNoAxesCombined,
  MapPin,
  Target,
} from "lucide-react";

import KpiCard from "@/components/dashboard/kpi-card";
import SalesCharts from "@/components/dashboard/sales-charts";
import ChartPanel from "@/components/dashboard/chart-panel";

import { useDashboard } from "@/components/layout/dashboard-provider";
import { useTheme } from "@/hooks/use-theme";
import { useSalesSummary } from "@/hooks/use-sales-summary";

import { mockSales } from "@/data/mock-sales";

import {
  filterSales,
  calculateSalesTrend,
  calculateCitySales,
} from "@/lib/sales-analytics";

const currency = new Intl.NumberFormat("es-CO", {
  style: "currency",
  currency: "COP",
  maximumFractionDigits: 0,
});

const number = new Intl.NumberFormat("es-CO");

const shortcuts = [
  {
    title: "Análisis de ventas",
    description: "Comportamiento diario, mensual y por hora",
    href: "/ventas",
    icon: ChartNoAxesCombined,
  },
  {
    title: "Distribución geográfica",
    description: "Ubicación y rendimiento de las tiendas",
    href: "/tiendas",
    icon: MapPin,
  },
  {
    title: "Metas comerciales",
    description: "Seguimiento de objetivos de venta",
    href: "/metas",
    icon: Target,
  },
];

export default function Home() {
  const { colors } = useTheme();
  const { filters } = useDashboard();

  const { indicators, loading, error } =
    useSalesSummary(filters);

  const filteredSales = useMemo(
    () => filterSales(mockSales, filters),
    [filters]
  );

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
      value: indicators
        ? currency.format(indicators.totalSales)
        : "—",
      color: colors.green,
    },
    {
      title: "Facturas",
      value: indicators
        ? number.format(indicators.invoiceCount)
        : "—",
      color: colors.blue,
    },
    {
      title: "Ticket promedio",
      value: indicators
        ? currency.format(indicators.averageTicket)
        : "—",
      color: colors.accent,
    },
    {
      title: "Clientes únicos",
      value: indicators
        ? number.format(indicators.customerCount)
        : "—",
      color: colors.purple,
    },
  ];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2
            className="text-2xl font-bold"
            style={{ color: colors.heading }}
          >
            Resumen comercial
          </h2>

          <p className="mt-1 text-sm opacity-70">
            Indicadores del Data Warehouse · COP
          </p>
        </div>

        <span
          className="rounded-full border px-3 py-1.5 text-xs"
          style={{
            borderColor: colors.border,
            color: error ? colors.red : colors.accent,
          }}
          aria-live="polite"
        >
          {loading
            ? "Consultando API..."
            : error
              ? "API no disponible"
              : "Datos recibidos desde API"}
        </span>
      </div>

      {error && (
        <p role="alert" style={{ color: colors.red }}>
          {error}
        </p>
      )}

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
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

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        {shortcuts.map((item) => {
          const Icon = item.icon;

          return (
            <Link
              key={item.href}
              href={item.href}
              className="rounded-xl border p-5 transition-transform hover:-translate-y-1"
              style={{
                backgroundColor: colors.panel,
                borderColor: colors.border,
              }}
            >
              <div className="flex items-center justify-between">
                <Icon
                  size={24}
                  style={{ color: colors.accent }}
                />
                <ArrowUpRight size={18} />
              </div>

              <h3 className="mt-4 font-semibold">
                {item.title}
              </h3>

              <p className="mt-2 text-xs opacity-70">
                {item.description}
              </p>
            </Link>
          );
        })}
      </div>

      <ChartPanel
        title="Exploración comercial"
        description="Visualizaciones de demostración con datos simulados."
      >
        <SalesCharts
          trend={salesTrend}
          citySales={citySales}
          colors={colors}
        />
      </ChartPanel>
    </div>
  );
}
