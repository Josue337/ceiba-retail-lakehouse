"use client";

import type { EChartsOption } from "echarts";

import ChartPanel from "@/components/dashboard/chart-panel";
import AnalyticsChart from "@/components/dashboard/analytics-chart";
import { useDashboard } from "@/components/layout/dashboard-provider";
import { useTheme } from "@/hooks/use-theme";
import { useCustomerAnalytics } from "@/hooks/use-customer-analytics";

import type { CustomerSegment } from "@/types/sales";

const currency = new Intl.NumberFormat("es-CO", {
  style: "currency",
  currency: "COP",
  maximumFractionDigits: 2,
});

const number = new Intl.NumberFormat("es-CO", {
  maximumFractionDigits: 2,
});

const integer = new Intl.NumberFormat("es-CO", {
  maximumFractionDigits: 0,
});

const segments: CustomerSegment[] = [
  "1",
  "2-3",
  "4-6",
  "7+",
];

const segmentLabels: Record<CustomerSegment, string> = {
  "1": "1 compra",
  "2-3": "2 a 3 compras",
  "4-6": "4 a 6 compras",
  "7+": "7 o más compras",
};

export default function CustomersPage() {
  const { filters } = useDashboard();
  const { colors } = useTheme();

  const {
    data,
    isPending,
    isError,
    invalidRange,
    refetch,
  } = useCustomerAnalytics(filters);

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
          Cargando comportamiento de clientes...
        </div>
      </ChartPanel>
    );
  }

  if (isError || !data) {
    return (
      <ChartPanel title="Análisis no disponible">
        <p role="alert" style={{ color: colors.red }}>
          No fue posible consultar los clientes.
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

  const summary = data.summary;

  const metrics = [
    {
      label: "Clientes compradores",
      value: integer.format(summary.customerCount),
      color: colors.accent,
    },
    {
      label: "Clientes recurrentes",
      value: integer.format(summary.recurrentCount),
      color: colors.blue,
    },
    {
      label: "Tasa de recurrencia",
      value: `${number.format(summary.recurrenceRate)} %`,
      color: colors.green,
    },
    {
      label: "Ticket promedio",
      value: currency.format(summary.averageTicket),
      color: colors.purple,
    },
    {
      label: "Frecuencia de compra",
      value: number.format(summary.averageFrequency),
      color: colors.blue,
    },
    {
      label: "Gasto por cliente",
      value: currency.format(summary.averageSpend),
      color: colors.accent,
    },
  ];

  const frequency = segments.map((segment) => {
    const item = data.frequency.find(
      (row) => row.segment === segment
    );

    return {
      segment,
      label: segmentLabels[segment],
      customerCount: item?.customerCount ?? 0,
      invoiceCount: item?.invoiceCount ?? 0,
      sales: item?.sales ?? 0,
    };
  });

  const monthly = [...data.monthly].sort(
    (a, b) => a.month.localeCompare(b.month)
  );

  const cities = [...data.cities]
    .sort((a, b) =>
      b.customerCount - a.customerCount ||
      a.city.localeCompare(b.city)
    )
    .slice(0, 10);

  const frequencyOption: EChartsOption = {
    color: [
      colors.accent,
      colors.blue,
      colors.green,
      colors.purple,
    ],

    tooltip: {
      trigger: "item",
      formatter: "{b}: {c} clientes ({d}%)",
    },

    legend: {
      bottom: 0,
      textStyle: {
        color: colors.text,
      },
    },

    series: [
      {
        name: "Clientes",
        type: "pie",
        radius: ["45%", "72%"],
        center: ["50%", "44%"],
        avoidLabelOverlap: true,
        stillShowZeroSum: false,

        label: {
          show: false,
        },

        emphasis: {
          label: {
            show: true,
            fontWeight: "bold",
            formatter: "{d}%",
          },
        },

        data: frequency.map((item) => ({
          name: item.label,
          value: item.customerCount,
        })),
      },
    ],
  };

  const monthlyOption: EChartsOption = {
    color: [colors.blue],

    tooltip: {
      trigger: "axis",
      valueFormatter: (value) =>
        `${integer.format(Number(value))} clientes`,
    },

    grid: {
      left: 15,
      right: 25,
      top: 25,
      bottom: monthly.length > 12 ? 65 : 25,
      containLabel: true,
    },

    xAxis: {
      type: "category",
      boundaryGap: false,
      data: monthly.map((item) => item.month),
      axisLabel: {
        color: colors.text,
      },
    },

    yAxis: {
      type: "value",
      minInterval: 1,
      axisLabel: {
        color: colors.text,
      },
      splitLine: {
        lineStyle: {
          color: colors.border,
          type: "dashed",
        },
      },
    },

    dataZoom: monthly.length > 12
      ? [
          { type: "inside" },
          {
            type: "slider",
            bottom: 5,
            textStyle: { color: colors.text },
          },
        ]
      : [],

    series: [
      {
        name: "Clientes compradores",
        type: "line",
        smooth: false,
        symbolSize: 8,
        showSymbol: monthly.length <= 24,
        areaStyle: {
          opacity: 0.12,
        },
        data: monthly.map(
          (item) => item.customerCount
        ),
      },
    ],
  };

  const citiesOption: EChartsOption = {
    color: [colors.accent],

    tooltip: {
      trigger: "axis",
      axisPointer: { type: "shadow" },
      valueFormatter: (value) =>
        `${integer.format(Number(value))} clientes`,
    },

    grid: {
      left: 15,
      right: 35,
      top: 15,
      bottom: 20,
      containLabel: true,
    },

    xAxis: {
      type: "value",
      minInterval: 1,
      axisLabel: {
        color: colors.text,
      },
      splitLine: {
        lineStyle: {
          color: colors.border,
          type: "dashed",
        },
      },
    },

    yAxis: {
      type: "category",
      inverse: true,
      data: cities.map((item) => item.city),
      axisLabel: {
        color: colors.text,
        width: 160,
        overflow: "truncate",
      },
    },

    series: [
      {
        name: "Clientes compradores",
        type: "bar",
        barMaxWidth: 28,
        itemStyle: {
          borderRadius: [0, 5, 5, 0],
        },
        data: cities.map(
          (item) => item.customerCount
        ),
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
          Comportamiento de clientes
        </h2>

        <p className="mt-2 text-sm opacity-70">
          Fuente: API del Data Warehouse · COP.
          Solo facturas con cliente identificado.
        </p>
      </div>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
        {metrics.map((metric) => (
          <section
            key={metric.label}
            className="rounded-xl border p-5"
            style={{
              backgroundColor: colors.panel,
              borderColor: colors.border,
            }}
          >
            <p className="text-sm opacity-70">
              {metric.label}
            </p>

            <p
              className="mt-3 break-words text-3xl font-bold"
              style={{ color: metric.color }}
            >
              {metric.value}
            </p>
          </section>
        ))}
      </div>

      {summary.customerCount === 0 ? (
        <ChartPanel title="Sin clientes compradores">
          No existen compras asociadas a clientes
          identificados para los filtros seleccionados.
        </ChartPanel>
      ) : (
        <>
          <div className="grid grid-cols-1 gap-6 xl:grid-cols-2">
            <ChartPanel
              title="Segmentación por frecuencia"
              description="Número de facturas aprobadas por cliente durante el período."
            >
              <AnalyticsChart
                option={frequencyOption}
                height={380}
              />
            </ChartPanel>

            <ChartPanel
              title="Evolución mensual de compradores"
              description="Clientes distintos en cada mes con compras registradas."
            >
              <AnalyticsChart
                option={monthlyOption}
                height={380}
              />
            </ChartPanel>
          </div>

          <ChartPanel
            title="Clientes compradores por municipio"
            description="Diez municipios con más compradores. Un cliente puede comprar en varios municipios."
          >
            <AnalyticsChart
              option={citiesOption}
              height={400}
            />
          </ChartPanel>

          <ChartPanel
            title="Detalle de segmentos comerciales"
            description="Distribución de clientes, facturas y ventas según frecuencia de compra."
          >
            <div className="overflow-x-auto">
              <table className="w-full min-w-[800px] text-left text-sm">
                <thead>
                  <tr
                    className="border-b"
                    style={{ borderColor: colors.border }}
                  >
                    {[
                      "Segmento",
                      "Clientes",
                      "Participación",
                      "Facturas",
                      "Ventas",
                      "Gasto por cliente",
                    ].map((label) => (
                      <th
                        key={label}
                        scope="col"
                        className="whitespace-nowrap px-3 py-4"
                        style={{ color: colors.heading }}
                      >
                        {label}
                      </th>
                    ))}
                  </tr>
                </thead>

                <tbody>
                  {frequency.map((item) => (
                    <tr
                      key={item.segment}
                      className="border-b"
                      style={{ borderColor: colors.border }}
                    >
                      <td className="px-3 py-4 font-semibold">
                        {item.label}
                      </td>

                      <td className="px-3 py-4">
                        {integer.format(item.customerCount)}
                      </td>

                      <td className="px-3 py-4">
                        {number.format(
                          item.customerCount /
                          summary.customerCount * 100
                        )} %
                      </td>

                      <td className="px-3 py-4">
                        {integer.format(item.invoiceCount)}
                      </td>

                      <td
                        className="whitespace-nowrap px-3 py-4"
                        style={{ color: colors.accent }}
                      >
                        {currency.format(item.sales)}
                      </td>

                      <td className="whitespace-nowrap px-3 py-4">
                        {item.customerCount > 0
                          ? currency.format(
                              item.sales / item.customerCount
                            )
                          : "N/D"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </ChartPanel>

          <ChartPanel title="Alcance de los indicadores">
            <div className="space-y-2 text-sm opacity-80">
              <p>
                Facturas de clientes identificados:{" "}
                {integer.format(summary.invoiceCount)}.
              </p>

              <p>
                Ventas asociadas a clientes identificados:{" "}
                {currency.format(summary.sales)}.
              </p>

              <p>
                La recurrencia se calcula dentro del período
                seleccionado. Los compradores distintos por
                municipio o mes no deben sumarse para obtener
                el total general.
              </p>
            </div>
          </ChartPanel>
        </>
      )}
    </div>
  );
}
