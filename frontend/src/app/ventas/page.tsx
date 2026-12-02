"use client";

import ChartPanel from "@/components/dashboard/chart-panel";
import AnalyticsChart from "@/components/dashboard/analytics-chart";
import { useDashboard } from "@/components/layout/dashboard-provider";
import { useTheme } from "@/hooks/use-theme";
import { useTemporalAnalytics } from "@/hooks/use-temporal-analytics";
import type { EChartsOption } from "echarts";

const currency = new Intl.NumberFormat("es-CO", {
  style: "currency",
  currency: "COP",
  maximumFractionDigits: 0,
});

const compact = new Intl.NumberFormat("es-CO", {
  notation: "compact",
  maximumFractionDigits: 1,
});

const weekdays = [
  "Lunes",
  "Martes",
  "Miércoles",
  "Jueves",
  "Viernes",
  "Sábado",
  "Domingo",
];

const hours = Array.from(
  { length: 24 },
  (_, hour) => `${String(hour).padStart(2, "0")}:00`
);

export default function SalesPage() {
  const { filters } = useDashboard();
  const { colors } = useTheme();

  const {
    data,
    isPending,
    isError,
    invalidRange,
    refetch,
  } = useTemporalAnalytics(filters);

  if (invalidRange) {
    return (
      <ChartPanel title="Rango de fechas inválido">
        Revisa las fechas seleccionadas.
      </ChartPanel>
    );
  }

  if (isPending) {
    return (
      <ChartPanel title="Consultando Data Warehouse">
        <div
          className="animate-pulse py-20 text-center"
          role="status"
        >
          Cargando análisis comercial...
        </div>
      </ChartPanel>
    );
  }

  if (isError || !data) {
    return (
      <ChartPanel title="Análisis no disponible">
        <p role="alert" style={{ color: colors.red }}>
          No fue posible consultar las ventas.
        </p>

        <button
          type="button"
          onClick={() => refetch()}
          className="mt-4 rounded-lg border px-4 py-2"
          style={{ borderColor: colors.border }}
        >
          Reintentar
        </button>
      </ChartPanel>
    );
  }

  if (data.daily.length === 0) {
    return (
      <ChartPanel title="Sin resultados">
        No existen facturas para los filtros seleccionados.
      </ChartPanel>
    );
  }

  function chartOption(
    labels: string[],
    values: number[],
    type: "line" | "bar",
    color: string
  ): EChartsOption {
    return {
      color: [color],

      tooltip: {
        trigger: "axis",
        valueFormatter: (value) =>
          currency.format(Number(value)),
      },

      grid: {
        left: 20,
        right: 20,
        top: 25,
        bottom: 50,
        containLabel: true,
      },

      xAxis: {
        type: "category",
        data: labels,
        axisLabel: {
          color: colors.text,
        },
      },

      yAxis: {
        type: "value",
        axisLabel: {
          color: colors.text,
          formatter: (value: number) =>
            `$${compact.format(value)}`,
        },
        splitLine: {
          lineStyle: {
            color: colors.border,
            type: "dashed",
          },
        },
      },

      dataZoom: labels.length > 12
        ? [
            { type: "inside" },
            {
              type: "slider",
              height: 15,
              bottom: 5,
            },
          ]
        : [],

      series:
        type === "line"
          ? [
              {
                name: "Ventas",
                type: "line",
                showSymbol: values.length < 40,
                symbolSize: 8,
                data: values,
                areaStyle: { opacity: 0.15 },
              },
            ]
          : [
              {
                name: "Ventas",
                type: "bar",
                data: values,
                itemStyle: {
                  borderRadius: [5, 5, 0, 0],
                },
              },
            ],
    };
  }

  const hourlyMap = new Map(
    data.hourly.map((item) => [
      item.hour,
      item.sales,
    ])
  );

  const hourlyValues = hours.map(
    (_, hour) => hourlyMap.get(hour) ?? 0
  );

  const heatmapMap = new Map(
    data.heatmap.map((item) => [
      `${item.weekday}-${item.hour}`,
      item.sales,
    ])
  );

  const heatmapValues = weekdays.flatMap(
    (_, day) =>
      hours.map((_, hour) => [
        hour,
        day,
        heatmapMap.get(`${day + 1}-${hour}`) ?? 0,
      ])
  );

  const minimum = Math.min(
    0,
    ...heatmapValues.map((item) => item[2])
  );

  const maximum = Math.max(
    1,
    ...heatmapValues.map((item) => item[2])
  );

  const heatmapOption: EChartsOption = {
    tooltip: {
      position: "top",
      formatter: (params) => {
        if (Array.isArray(params)) return "";

        const value = params.value;

        if (!Array.isArray(value)) return "";

        const hour = Number(value[0]);
        const day = Number(value[1]);
        const sales = Number(value[2]);

        return `${weekdays[day]} · ${hours[hour]}<br/>${currency.format(sales)}`;
      },
    },

    grid: {
      left: 20,
      right: 20,
      top: 15,
      bottom: 70,
      containLabel: true,
    },

    xAxis: {
      type: "category",
      data: hours,
      axisLabel: {
        color: colors.text,
        interval: 2,
      },
      splitArea: { show: true },
    },

    yAxis: {
      type: "category",
      data: weekdays,
      inverse: true,
      axisLabel: {
        color: colors.text,
      },
      splitArea: { show: true },
    },

    visualMap: {
      min: minimum,
      max: maximum,
      calculable: true,
      orient: "horizontal",
      left: "center",
      bottom: 5,
      textStyle: { color: colors.text },
      inRange: {
        color: [
          colors.panel,
          "#b45309",
          "#f59e0b",
          "#fde047",
        ],
      },
    },

    series: [
      {
        name: "Ventas COP",
        type: "heatmap",
        data: heatmapValues,
        itemStyle: {
          borderColor: colors.border,
          borderWidth: 1,
        },
        emphasis: {
          itemStyle: {
            shadowBlur: 8,
          },
        },
      },
    ],
  };

  return (
    <div className="space-y-6">
      <div>
        <h2
          className="text-2xl font-bold"
          style={{ color: colors.heading }}
        >
          Comportamiento comercial
        </h2>

        <p className="mt-2 text-sm opacity-70">
          Fuente: API del Data Warehouse · COP
        </p>
      </div>

      <ChartPanel
        title="Ventas por día"
        description="Evolución diaria de ventas registradas."
      >
        <AnalyticsChart
          option={chartOption(
            data.daily.map((item) => item.date),
            data.daily.map((item) => item.sales),
            "line",
            colors.accent
          )}
          height={380}
        />
      </ChartPanel>

      <div className="grid grid-cols-1 gap-6 xl:grid-cols-2">
        <ChartPanel
          title="Ventas mensuales"
          description="Comparación por mes."
        >
          <AnalyticsChart
            option={chartOption(
              data.monthly.map((item) => item.month),
              data.monthly.map((item) => item.sales),
              "bar",
              colors.blue
            )}
          />
        </ChartPanel>

        <ChartPanel
          title="Ventas por hora"
          description="Distribución de ventas en las 24 horas."
        >
          <AnalyticsChart
            option={chartOption(
              hours,
              hourlyValues,
              "bar",
              colors.green
            )}
          />
        </ChartPanel>
      </div>

      <ChartPanel
        title="Mapa de calor temporal"
        description="Ventas acumuladas por día de la semana y hora."
      >
        <AnalyticsChart
          option={heatmapOption}
          height={380}
        />
      </ChartPanel>
    </div>
  );
}
