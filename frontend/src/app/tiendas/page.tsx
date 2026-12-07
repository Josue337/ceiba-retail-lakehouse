"use client";

import { describeQueryError } from "@/lib/dashboard-api";

import dynamic from "next/dynamic";
import type { EChartsOption } from "echarts";

import ChartPanel from "@/components/dashboard/chart-panel";
import AnalyticsChart from "@/components/dashboard/analytics-chart";
import { useDashboard } from "@/components/layout/dashboard-provider";
import { useTheme } from "@/hooks/use-theme";
import { useDashboardCatalog } from "@/hooks/use-dashboard-catalog";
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
  const { filters, setFilters } = useDashboard();
  const { colors } = useTheme();
  const catalog = useDashboardCatalog();

  const {
    data,
    isPending,
    isError,
    isFetching,
    error,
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
          className="py-5 text-center"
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
          {describeQueryError(error)}
        </p>

        <button
          type="button"
          disabled={isFetching}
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
    color: string,
    selectable = false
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
          barMaxWidth: 25,
          cursor: selectable ? "pointer" : "default",
          itemStyle: {
            borderRadius: [0, 5, 5, 0],
          },
        },
      ],
    };
  }

  const topCities = municipalities.slice(0, 10);
  const topStores = stores.slice(0, 10);
  const canSelectCity = catalog.isSuccess && !filters.city && !filters.storeId;
  const canSelectStore = catalog.isSuccess && !filters.storeId;

  const topProductivity = productivity.slice(0, 10);

  return (
    <div className="report-stack">
      <div className="report-kpis">
        {metrics.map((metric) => (
          <section
            key={metric.label}
            className="report-kpi"
            style={{
              backgroundColor: colors.panel,
              borderColor: colors.border,
            }}
          >
            <p className="text-sm opacity-70">
              {metric.label}
            </p>

            <p
              className="report-kpi-value"
              style={{ color: metric.color }}
            >
              {metric.value}
            </p>
          </section>
        ))}
      </div>

      <div className="report-grid report-grid--wide">
        <ChartPanel
          title="Distribución geográfica de ventas"
          description="Ventas consolidadas por municipio mediante códigos DANE."
        >
          <GeographicMap
            municipalities={municipalities}
          />
        </ChartPanel>

        <ChartPanel
          title="Ranking de municipios"
          description={canSelectCity ? "Selecciona una barra para filtrar por ciudad." : "Diez municipios con mayores ventas."}
        >
          <AnalyticsChart
            option={rankingOption(
              topCities.map(
                (item) =>
                  `${item.city ?? "Sin nombre"} (${item.municipalityCode})`
              ),
              topCities.map((item) => item.sales),
              colors.accent,
              canSelectCity
            )}
            onSelect={canSelectCity ? (index) => {
              const city = topCities[index]?.city;
              if (city && catalog.data?.cities.includes(city)) {
                setFilters({ ...filters, city, storeId: "" });
              }
            } : undefined}
          />
        </ChartPanel>
      </div>

      <div className="report-grid">
        <ChartPanel
          title="Ranking de establecimientos"
          description={canSelectStore ? "Selecciona una barra para filtrar por tienda." : "Diez tiendas con mayores ventas."}
        >
          <AnalyticsChart
            option={rankingOption(
              topStores.map((item) => item.storeId),
              topStores.map((item) => item.sales),
              colors.blue,
              canSelectStore
            )}
            onSelect={canSelectStore ? (index) => {
              const storeId = topStores[index]?.storeId;
              if (storeId && catalog.data?.stores.some((store) => store.id === storeId)) {
                setFilters({ ...filters, storeId });
              }
            } : undefined}
          />
        </ChartPanel>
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
            />
          ) : (
            <p className="py-10 text-center opacity-70">
              No hay superficies comerciales válidas.
            </p>
          )}
        </ChartPanel>
      </div>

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
