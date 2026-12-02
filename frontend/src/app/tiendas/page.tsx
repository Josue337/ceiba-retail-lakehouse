"use client";

import dynamic from "next/dynamic";
import type { EChartsOption } from "echarts";

import ChartPanel from "@/components/dashboard/chart-panel";
import AnalyticsChart from "@/components/dashboard/analytics-chart";
import { useDashboard } from "@/components/layout/dashboard-provider";
import { useTheme } from "@/hooks/use-theme";
import { useGeographicAnalytics } from "@/hooks/use-geographic-analytics";
import { aggregateMunicipalities } from "@/lib/geographic-analytics";

const GeographicMap = dynamic(
  () => import("@/components/dashboard/geographic-map"),
  {
    ssr: false,
    loading: () => (
      <div className="flex h-96 items-center justify-center">
        Cargando mapa geográfico...
      </div>
    ),
  }
);

const currency = new Intl.NumberFormat("es-CO", {
  style: "currency",
  currency: "COP",
  maximumFractionDigits: 2,
});

const compact = new Intl.NumberFormat("es-CO", {
  notation: "compact",
  maximumFractionDigits: 1,
});

const number = new Intl.NumberFormat("es-CO");

export default function StoresPage() {
  const { filters } = useDashboard();
  const { colors } = useTheme();

  const {
    data,
    isPending,
    isError,
    invalidRange,
    refetch,
  } = useGeographicAnalytics(filters);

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
          Cargando información geográfica...
        </div>
      </ChartPanel>
    );
  }

  if (isError || !data) {
    return (
      <ChartPanel title="Análisis no disponible">
        <p role="alert" style={{ color: colors.red }}>
          No fue posible consultar los establecimientos.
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

  if (data.stores.length === 0) {
    return (
      <ChartPanel title="Sin resultados">
        No existen tiendas con ventas para los filtros
        seleccionados.
      </ChartPanel>
    );
  }

  const stores = [...data.stores].sort(
    (a, b) => b.sales - a.sales
  );

  const municipalities = aggregateMunicipalities(stores);

  const totalSales = stores.reduce(
    (sum, item) => sum + item.sales,
    0
  );

  const totalInvoices = stores.reduce(
    (sum, item) => sum + item.invoiceCount,
    0
  );

  const averageTicket = totalInvoices > 0
    ? totalSales / totalInvoices
    : 0;

  const metrics = [
    {
      label: "Ventas totales",
      value: currency.format(totalSales),
      color: colors.accent,
    },
    {
      label: "Tiendas con ventas",
      value: number.format(stores.length),
      color: colors.blue,
    },
    {
      label: "Municipios con ventas",
      value: number.format(municipalities.length),
      color: colors.purple,
    },
    {
      label: "Ticket promedio",
      value: currency.format(averageTicket),
      color: colors.green,
    },
  ];

  const productivity = stores
    .filter((item) => item.salesPerM2 !== null)
    .sort(
      (a, b) =>
        (b.salesPerM2 ?? 0) - (a.salesPerM2 ?? 0)
    );

  function rankingOption(
    labels: string[],
    values: number[],
    color: string
  ): EChartsOption {
    return {
      color: [color],

      tooltip: {
        trigger: "axis",
        axisPointer: { type: "shadow" },
        valueFormatter: (value) =>
          currency.format(Number(value)),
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

      yAxis: {
        type: "category",
        inverse: true,
        data: labels,
        axisLabel: {
          color: colors.text,
          width: 120,
          overflow: "truncate",
        },
      },

      series: [
        {
          type: "bar",
          name: "Importe COP",
          data: values,
          barMaxWidth: 28,
          itemStyle: {
            borderRadius: [0, 5, 5, 0],
          },
        },
      ],
    };
  }

  const topCities = municipalities.slice(0, 10);
  const topStores = stores.slice(0, 10);
  const topProductivity = productivity.slice(0, 10);

  return (
    <div className="space-y-6">
      <div>
        <h2
          className="text-2xl font-bold"
          style={{ color: colors.heading }}
        >
          Rendimiento geográfico comercial
        </h2>

        <p className="mt-2 text-sm opacity-70">
          Fuente: API del Data Warehouse · COP
        </p>
      </div>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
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
              className="mt-3 break-words text-2xl font-bold"
              style={{ color: metric.color }}
            >
              {metric.value}
            </p>
          </section>
        ))}
      </div>

      <ChartPanel
        title="Distribución geográfica de ventas"
        description="Ventas consolidadas por municipio mediante códigos DANE."
      >
        <GeographicMap
          municipalities={municipalities}
        />
      </ChartPanel>

      <div className="grid grid-cols-1 gap-6 xl:grid-cols-2">
        <ChartPanel
          title="Ranking de municipios"
          description="Diez municipios con mayores ventas."
        >
          <AnalyticsChart
            option={rankingOption(
              topCities.map(
                (item) =>
                  `${item.city ?? "Sin nombre"} (${item.municipalityCode})`
              ),
              topCities.map((item) => item.sales),
              colors.accent
            )}
            height={380}
          />
        </ChartPanel>

        <ChartPanel
          title="Ranking de establecimientos"
          description="Diez tiendas con mayores ventas."
        >
          <AnalyticsChart
            option={rankingOption(
              topStores.map((item) => item.storeId),
              topStores.map((item) => item.sales),
              colors.blue
            )}
            height={380}
          />
        </ChartPanel>
      </div>

      <ChartPanel
        title="Productividad comercial"
        description="Ventas del período por metro cuadrado de superficie comercial."
      >
        {topProductivity.length > 0 ? (
          <AnalyticsChart
            option={rankingOption(
              topProductivity.map(
                (item) => item.storeId
              ),
              topProductivity.map(
                (item) => item.salesPerM2 ?? 0
              ),
              colors.green
            )}
            height={380}
          />
        ) : (
          <p className="py-10 text-center opacity-70">
            No hay superficies comerciales válidas.
          </p>
        )}
      </ChartPanel>

      <ChartPanel
        title="Detalle de establecimientos"
        description={`${stores.length} establecimientos · ${number.format(totalInvoices)} facturas`}
      >
        <div className="overflow-x-auto">
          <table className="w-full min-w-[1000px] text-left text-sm">
            <thead>
              <tr
                className="border-b"
                style={{ borderColor: colors.border }}
              >
                {[
                  "Código",
                  "Establecimiento",
                  "Municipio",
                  "Formato",
                  "Ventas",
                  "Facturas",
                  "Ticket promedio",
                  "Área m²",
                  "Ventas/m²",
                ].map((label) => (
                  <th
                    key={label}
                    className="whitespace-nowrap px-3 py-4"
                    scope="col"
                    style={{ color: colors.heading }}
                  >
                    {label}
                  </th>
                ))}
              </tr>
            </thead>

            <tbody>
              {stores.map((store) => (
                <tr
                  key={store.storeId}
                  className="border-b"
                  style={{ borderColor: colors.border }}
                >
                  <td className="px-3 py-4 font-semibold">
                    {store.storeId}
                  </td>

                  <td className="px-3 py-4">
                    {store.storeName}
                  </td>

                  <td className="px-3 py-4">
                    {store.city ?? "Sin información"}
                  </td>

                  <td className="px-3 py-4">
                    {store.storeFormat}
                  </td>

                  <td
                    className="whitespace-nowrap px-3 py-4"
                    style={{ color: colors.accent }}
                  >
                    {currency.format(store.sales)}
                  </td>

                  <td className="px-3 py-4">
                    {number.format(store.invoiceCount)}
                  </td>

                  <td className="whitespace-nowrap px-3 py-4">
                    {currency.format(store.averageTicket)}
                  </td>

                  <td className="px-3 py-4">
                    {store.areaM2 === null
                      ? "N/D"
                      : number.format(store.areaM2)}
                  </td>

                  <td className="whitespace-nowrap px-3 py-4">
                    {store.salesPerM2 === null
                      ? "N/D"
                      : currency.format(store.salesPerM2)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </ChartPanel>
    </div>
  );
}
