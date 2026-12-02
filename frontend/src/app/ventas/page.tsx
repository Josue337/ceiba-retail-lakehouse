"use client";

import { useMemo } from "react";
import { Clock, CalendarDays } from "lucide-react";

import ChartPanel from "@/components/dashboard/chart-panel";
import AnalyticsChart from "@/components/dashboard/analytics-chart";

import { useDashboard } from "@/components/layout/dashboard-provider";
import { useTheme } from "@/hooks/use-theme";
import { mockSales } from "@/data/mock-sales";
import { filterSales } from "@/lib/sales-analytics";

import type { EChartsOption } from "echarts";

export default function SalesPage() {
  const { filters } = useDashboard();
  const { colors } = useTheme();

  const { daily, monthly } = useMemo(() => {
    const sales = filterSales(mockSales, filters);

    const days = new Map<string, number>();
    const months = new Map<string, number>();

    for (const sale of sales) {
      const day = sale.date.slice(0, 10);
      const month = sale.date.slice(0, 7);

      days.set(day, (days.get(day) ?? 0) + sale.amount);

      months.set(
        month,
        (months.get(month) ?? 0) + sale.amount
      );
    }

    return {
      daily: [...days.entries()].sort(
        (a, b) => a[0].localeCompare(b[0])
      ),
      monthly: [...months.entries()].sort(
        (a, b) => a[0].localeCompare(b[0])
      ),
    };
  }, [filters]);

  function chartOption(
    data: [string, number][],
    type: "line" | "bar",
    color: string
  ): EChartsOption {
    return {
      color: [color],
      tooltip: {
        trigger: "axis",
        valueFormatter: (value) =>
          new Intl.NumberFormat("es-CO", {
            style: "currency",
            currency: "COP",
            maximumFractionDigits: 0,
          }).format(Number(value)),
      },
      grid: {
        left: 15,
        right: 20,
        top: 25,
        bottom: 50,
        containLabel: true,
      },
      xAxis: {
        type: "category",
        data: data.map(([label]) => label),
        axisLabel: {
          color: colors.text,
        },
      },
      yAxis: {
        type: "value",
        axisLabel: {
          color: colors.text,
          formatter: (value: number) =>
            `$${(value / 1000000).toFixed(1)}M`,
        },
        splitLine: {
          lineStyle: {
            color: colors.border,
            type: "dashed",
          },
        },
      },
      dataZoom: [
        {
          type: "inside",
        },
        {
          type: "slider",
          height: 15,
          bottom: 5,
        },
      ],
      series:
        type === "line"
          ? [
              {
                name: "Ventas",
                type: "line",
                smooth: true,
                showSymbol: false,
                data: data.map(([, value]) => value),
                areaStyle: {
                  opacity: 0.15,
                },
              },
            ]
          : [
              {
                name: "Ventas",
                type: "bar",
                data: data.map(([, value]) => value),
                itemStyle: {
                  borderRadius: [5, 5, 0, 0],
                },
              },
            ],
    };
  }

  return (
    <div className="space-y-6">
      <p className="text-sm opacity-70">
        Análisis temporal · Datos simulados de demostración
      </p>

      <ChartPanel
        title="Ventas por día"
        description="Evolución diaria de ingresos en COP."
      >
        <AnalyticsChart
          option={chartOption(daily, "line", colors.accent)}
          height={360}
        />
      </ChartPanel>

      <div className="grid grid-cols-1 gap-6 xl:grid-cols-2">
        <ChartPanel
          title="Ventas mensuales"
          description="Comparación de ingresos por mes."
        >
          <AnalyticsChart
            option={chartOption(monthly, "bar", colors.blue)}
          />
        </ChartPanel>

        <ChartPanel
          title="Ventas por hora"
          description="Distribución comercial durante las 24 horas."
        >
          <div className="flex h-80 flex-col items-center justify-center gap-3 text-center">
            <Clock
              size={40}
              style={{ color: colors.accent }}
            />

            <p className="font-medium">
              Pendiente de conexión con Gold
            </p>

            <p className="max-w-xs text-sm opacity-60">
              Esta visualización utilizará la hora real
              de facturación del Data Warehouse.
            </p>
          </div>
        </ChartPanel>
      </div>

      <ChartPanel
        title="Mapa de calor temporal"
        description="Actividad comercial por día de la semana y hora."
      >
        <div className="flex h-56 flex-col items-center justify-center gap-3 text-center">
          <CalendarDays
            size={40}
            style={{ color: colors.accent }}
          />

          <p className="font-medium">
            Matriz de actividad 7 × 24
          </p>

          <p className="text-sm opacity-60">
            Pendiente del endpoint de actividad temporal.
          </p>
        </div>
      </ChartPanel>
    </div>
  );
}
