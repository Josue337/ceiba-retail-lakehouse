"use client";

import Link from "next/link";
import {
  ArrowRight,
  ChartNoAxesCombined,
  CreditCard,
  Database,
  DollarSign,
  Package,
  Receipt,
  ShoppingCart,
  Store,
  Target,
  Users,
} from "lucide-react";

import type { EChartsOption } from "echarts";

import AnalyticsChart from "@/components/dashboard/analytics-chart";
import ChartPanel from "@/components/dashboard/chart-panel";

import { useDashboard } from "@/components/layout/dashboard-provider";
import { useTheme } from "@/hooks/use-theme";
import { useSalesSummary } from "@/hooks/use-sales-summary";
import { useTemporalAnalytics } from "@/hooks/use-temporal-analytics";
import { useGeographicAnalytics } from "@/hooks/use-geographic-analytics";

const currency = new Intl.NumberFormat("es-CO", {
  style: "currency",
  currency: "COP",
  maximumFractionDigits: 0,
});

const integer = new Intl.NumberFormat("es-CO");

const modules = [
  {
    title: "Ventas",
    href: "/ventas",
    icon: ChartNoAxesCombined,
    description: "Tendencias, horarios y comportamiento temporal.",
  },
  {
    title: "Tiendas",
    href: "/tiendas",
    icon: Store,
    description: "Distribución geográfica y rendimiento comercial.",
  },
  {
    title: "Clientes",
    href: "/clientes",
    icon: Users,
    description: "Frecuencia, recurrencia y comportamiento de compra.",
  },
  {
    title: "Productos",
    href: "/productos",
    icon: Package,
    description: "Categorías, marcas y desempeño de productos.",
  },
  {
    title: "Pagos",
    href: "/pagos",
    icon: CreditCard,
    description: "Medios de pago y conciliación financiera.",
  },
  {
    title: "Metas",
    href: "/metas",
    icon: Target,
    description: "Cumplimiento de objetivos comerciales.",
  },
  {
    title: "Lakehouse",
    href: "/lakehouse",
    icon: Database,
    description: "Arquitectura, inventario y auditoría del DW.",
  },
];

export default function OverviewPage() {
  const { filters } = useDashboard();
  const { colors } = useTheme();

  const summary = useSalesSummary(filters);
  const temporal = useTemporalAnalytics(filters);
  const geography = useGeographicAnalytics(filters);

  const invalidRange = Boolean(
    filters.startDate &&
    filters.endDate &&
    filters.startDate > filters.endDate
  );

  const indicators = summary.indicators;

  const cards = [
    {
      title: "Ventas totales",
      value: indicators
        ? currency.format(indicators.totalSales)
        : "—",
      icon: DollarSign,
      color: colors.accent,
    },
    {
      title: "Facturas",
      value: indicators
        ? integer.format(indicators.invoiceCount)
        : "—",
      icon: Receipt,
      color: colors.blue,
    },
    {
      title: "Ticket promedio",
      value: indicators
        ? currency.format(indicators.averageTicket)
        : "—",
      icon: ShoppingCart,
      color: colors.green,
    },
    {
      title: "Clientes únicos",
      value: indicators
        ? integer.format(indicators.customerCount)
        : "—",
      icon: Users,
      color: colors.purple,
    },
  ];

  const sameMonth = Boolean(
    filters.startDate &&
    filters.endDate &&
    filters.startDate.slice(0, 7) ===
      filters.endDate.slice(0, 7)
  );

  const trend = sameMonth
    ? (temporal.data?.daily ?? []).map((item) => ({
        period: item.date,
        sales: item.sales,
      }))
    : (temporal.data?.monthly ?? []).map((item) => ({
        period: item.month,
        sales: item.sales,
      }));

  trend.sort((a, b) =>
    a.period.localeCompare(b.period)
  );

  const cities = new Map<
    string,
    { name: string; sales: number }
  >();

  for (const store of geography.data?.stores ?? []) {
    const key = store.municipalityCode;

    const current = cities.get(key) ?? {
      name: [
        store.city ?? "Sin municipio",
        store.department,
      ].filter(Boolean).join(" · "),
      sales: 0,
    };

    current.sales += store.sales;

    cities.set(key, current);
  }

  const cityRanking = [...cities.values()]
    .sort((a, b) => b.sales - a.sales)
    .slice(0, 10);

  const trendOption: EChartsOption = {
    color: [colors.blue],
    tooltip: {
      trigger: "axis",
      valueFormatter: (value) =>
        currency.format(Number(value)),
    },
    grid: {
      left: 15,
      right: 20,
      top: 25,
      bottom: 35,
      containLabel: true,
    },
    xAxis: {
      type: "category",
      data: trend.map((item) => item.period),
      axisLabel: {
        color: colors.text,
      },
    },
    yAxis: {
      type: "value",
      axisLabel: {
        color: colors.text,
        formatter: (value: number) =>
          integer.format(value),
      },
      splitLine: {
        lineStyle: {
          color: colors.border,
        },
      },
    },
    series: [
      {
        name: "Ventas",
        type: "line",
        data: trend.map((item) => item.sales),
        symbolSize: 8,
        lineStyle: {
          width: 3,
        },
        areaStyle: {
          opacity: 0.12,
        },
      },
    ],
  };

  const cityOption: EChartsOption = {
    color: [colors.green],
    tooltip: {
      trigger: "axis",
      valueFormatter: (value) =>
        currency.format(Number(value)),
    },
    grid: {
      left: 10,
      right: 25,
      top: 20,
      bottom: 25,
      containLabel: true,
    },
    xAxis: {
      type: "value",
      axisLabel: {
        color: colors.text,
        formatter: (value: number) =>
          integer.format(value),
      },
      splitLine: {
        lineStyle: {
          color: colors.border,
        },
      },
    },
    yAxis: {
      type: "category",
      inverse: true,
      data: cityRanking.map((item) => item.name),
      axisLabel: {
        color: colors.text,
        width: 150,
        overflow: "truncate",
      },
    },
    series: [
      {
        name: "Ventas",
        type: "bar",
        data: cityRanking.map((item) => item.sales),
        barMaxWidth: 32,
        itemStyle: {
          borderRadius: 4,
        },
      },
    ],
  };

  return (
    <div className="space-y-6">
      <div>
        <h1
          className="text-2xl font-bold sm:text-3xl"
          style={{ color: colors.heading }}
        >
          Vista general
        </h1>

        <p className="mt-2 text-sm opacity-75">
          Resumen ejecutivo de la operación comercial.
          Indicadores obtenidos del Data Warehouse.
        </p>
      </div>

      {invalidRange ? (
        <p
          role="alert"
          className="rounded-xl border p-5"
          style={{
            borderColor: colors.red,
            color: colors.red,
          }}
        >
          Corrige el rango de fechas para consultar
          los indicadores comerciales.
        </p>
      ) : (
        <>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
            {cards.map((card) => {
              const Icon = card.icon;

              return (
                <section
                  key={card.title}
                  className="min-w-0 rounded-xl border p-5"
                  style={{
                    backgroundColor: colors.panel,
                    borderColor: colors.border,
                  }}
                >
                  <div className="flex items-center justify-between gap-3">
                    <p className="text-sm opacity-75">
                      {card.title}
                    </p>

                    <Icon
                      size={24}
                      color={card.color}
                    />
                  </div>

                  <p
                    className="mt-4 break-words text-2xl font-bold"
                    style={{ color: card.color }}
                  >
                    {card.value}
                  </p>
                </section>
              );
            })}
          </div>

          {summary.loading && (
            <p role="status" className="text-sm opacity-70">
              Consultando indicadores comerciales...
            </p>
          )}

          {summary.error && (
            <p role="alert" style={{ color: colors.red }}>
              {summary.error}
            </p>
          )}

          {indicators?.invoiceCount === 0 && (
            <p className="rounded-xl border p-4 text-sm"
              style={{ borderColor: colors.border }}
            >
              No hay facturas aprobadas para los
              filtros seleccionados.
            </p>
          )}

          <div className="grid grid-cols-1 gap-6 xl:grid-cols-2">
            <ChartPanel
              title="Evolución de ventas"
              description={
                sameMonth
                  ? "Ventas diarias del período seleccionado."
                  : "Ventas mensuales del período seleccionado."
              }
            >
              {temporal.isPending ? (
                <p role="status" className="py-12 text-center text-sm">
                  Consultando evolución de ventas...
                </p>
              ) : temporal.isError ? (
                <div className="space-y-3 py-8 text-center">
                  <p role="alert" style={{ color: colors.red }}>
                    No fue posible consultar las ventas.
                  </p>

                  <button
                    type="button"
                    onClick={() => temporal.refetch()}
                    className="rounded-lg border px-4 py-2 text-sm"
                    style={{ borderColor: colors.border }}
                  >
                    Reintentar
                  </button>
                </div>
              ) : trend.length === 0 ? (
                <p className="py-12 text-center text-sm opacity-70">
                  No hay ventas para este período.
                </p>
              ) : (
                <AnalyticsChart option={trendOption} />
              )}
            </ChartPanel>

            <ChartPanel
              title="Ventas por municipio"
              description="Los diez municipios con mayores ventas."
            >
              {geography.isPending ? (
                <p role="status" className="py-12 text-center text-sm">
                  Consultando distribución geográfica...
                </p>
              ) : geography.isError ? (
                <div className="space-y-3 py-8 text-center">
                  <p role="alert" style={{ color: colors.red }}>
                    No fue posible consultar los municipios.
                  </p>

                  <button
                    type="button"
                    onClick={() => geography.refetch()}
                    className="rounded-lg border px-4 py-2 text-sm"
                    style={{ borderColor: colors.border }}
                  >
                    Reintentar
                  </button>
                </div>
              ) : cityRanking.length === 0 ? (
                <p className="py-12 text-center text-sm opacity-70">
                  No hay ventas geográficas para este período.
                </p>
              ) : (
                <AnalyticsChart option={cityOption} />
              )}
            </ChartPanel>
          </div>
        </>
      )}

      <section className="space-y-4">
        <h2
          className="text-xl font-semibold"
          style={{ color: colors.heading }}
        >
          Explorar análisis
        </h2>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
          {modules.map((module) => {
            const Icon = module.icon;

            return (
              <Link
                key={module.href}
                href={module.href}
                className="group rounded-xl border p-5 transition-transform hover:-translate-y-1"
                style={{
                  backgroundColor: colors.panel,
                  borderColor: colors.border,
                }}
              >
                <div className="flex items-center justify-between">
                  <Icon
                    size={26}
                    color={colors.accent}
                  />

                  <ArrowRight
                    size={18}
                    color={colors.accent}
                  />
                </div>

                <h3
                  className="mt-4 font-semibold"
                  style={{ color: colors.heading }}
                >
                  {module.title}
                </h3>

                <p className="mt-2 text-sm opacity-70">
                  {module.description}
                </p>
              </Link>
            );
          })}
        </div>
      </section>

      <p className="text-xs opacity-65">
        Fuente: Data Warehouse PostgreSQL.
        Los indicadores consideran los estados de
        facturación aprobados en el DW. Las consultas
        independientes pueden actualizarse en momentos
        diferentes.
      </p>
    </div>
  );
}
