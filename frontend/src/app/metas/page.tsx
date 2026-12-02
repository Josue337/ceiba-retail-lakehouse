"use client";

import { useState } from "react";
import type { EChartsOption } from "echarts";

import ChartPanel from "@/components/dashboard/chart-panel";
import AnalyticsChart from "@/components/dashboard/analytics-chart";
import { useDashboard } from "@/components/layout/dashboard-provider";
import { useTheme } from "@/hooks/use-theme";
import { useTargetAnalytics } from "@/hooks/use-target-analytics";

import type {
  TargetDetail,
  TargetStatus,
} from "@/types/sales";

const currency = new Intl.NumberFormat("es-CO", {
  style: "currency",
  currency: "COP",
  maximumFractionDigits: 2,
});

const number = new Intl.NumberFormat("es-CO", {
  maximumFractionDigits: 2,
});

const compact = new Intl.NumberFormat("es-CO", {
  notation: "compact",
  maximumFractionDigits: 1,
});

const PAGE_SIZE = 10;

const statusLabels: Record<TargetStatus, string> = {
  achieved: "Meta alcanzada",
  below_target: "Bajo la meta",
  no_target: "Sin meta válida",
  partial_period: "Período parcial",
};

function money(value: number | null) {
  return value === null
    ? "N/D"
    : currency.format(value);
}

function percentage(value: number | null) {
  return value === null
    ? "N/D"
    : `${number.format(value)} %`;
}

function TargetTable({
  details,
}: {
  details: TargetDetail[];
}) {
  const { colors } = useTheme();

  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("all");
  const [page, setPage] = useState(1);

  const term = search.trim().toLowerCase();

  const filtered = details.filter((item) => {
    const matchesSearch = [
      item.storeId,
      item.storeName,
      item.city ?? "",
      item.month,
    ].some((value) =>
      value.toLowerCase().includes(term)
    );

    return matchesSearch &&
      (status === "all" || item.status === status);
  });

  const pageCount = Math.max(
    1,
    Math.ceil(filtered.length / PAGE_SIZE)
  );

  const currentPage = Math.min(page, pageCount);

  const visible = filtered.slice(
    (currentPage - 1) * PAGE_SIZE,
    currentPage * PAGE_SIZE
  );

  function statusColor(value: TargetStatus) {
    if (value === "achieved") return colors.green;
    if (value === "below_target") return colors.red;
    if (value === "partial_period") return colors.accent;
    return colors.text;
  }

  return (
    <ChartPanel
      title="Detalle por tienda y mes"
      description="Metas originales, ventas y resultados comparables."
    >
      <div className="mb-5 flex flex-wrap gap-3">
        <input
          aria-label="Buscar tienda o mes"
          placeholder="Buscar tienda, ciudad o mes..."
          value={search}
          onChange={(event) => {
            setSearch(event.target.value);
            setPage(1);
          }}
          className="min-w-0 flex-1 rounded-lg border px-4 py-2"
          style={{
            borderColor: colors.border,
            backgroundColor: colors.panel,
          }}
        />

        <select
          aria-label="Estado de cumplimiento"
          value={status}
          onChange={(event) => {
            setStatus(event.target.value);
            setPage(1);
          }}
          className="rounded-lg border px-4 py-2"
          style={{
            borderColor: colors.border,
            backgroundColor: colors.panel,
          }}
        >
          <option value="all">Todos los estados</option>

          {Object.entries(statusLabels).map(
            ([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            )
          )}
        </select>
      </div>

      {visible.length === 0 ? (
        <p className="py-8 text-center opacity-70">
          No hay registros para esta selección.
        </p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[1100px] text-left text-sm">
            <thead>
              <tr
                className="border-b"
                style={{
                  borderColor: colors.border,
                  color: colors.heading,
                }}
              >
                {[
                  "Tienda",
                  "Ciudad",
                  "Mes",
                  "Meta original",
                  "Ventas",
                  "Facturas",
                  "Cumplimiento",
                  "Brecha",
                  "Estado",
                ].map((label) => (
                  <th
                    key={label}
                    scope="col"
                    className="whitespace-nowrap px-3 py-4"
                  >
                    {label}
                  </th>
                ))}
              </tr>
            </thead>

            <tbody>
              {visible.map((item) => (
                <tr
                  key={`${item.storeId}:${item.month}`}
                  className="border-b"
                  style={{ borderColor: colors.border }}
                >
                  <td className="px-3 py-4">
                    <p className="font-semibold">
                      {item.storeName}
                    </p>
                    <p className="font-mono text-xs opacity-70">
                      {item.storeId}
                    </p>
                  </td>

                  <td className="px-3 py-4">
                    {item.city ?? "N/D"}
                  </td>

                  <td className="px-3 py-4">
                    {item.month}
                  </td>

                  <td className="whitespace-nowrap px-3 py-4">
                    {money(item.target)}
                  </td>

                  <td className="whitespace-nowrap px-3 py-4">
                    {money(item.sales)}
                  </td>

                  <td className="px-3 py-4">
                    {number.format(item.invoiceCount)}
                  </td>

                  <td
                    className="whitespace-nowrap px-3 py-4 font-semibold"
                    style={{ color: statusColor(item.status) }}
                  >
                    {percentage(item.achievement)}
                  </td>

                  <td className="whitespace-nowrap px-3 py-4">
                    {money(item.gap)}
                  </td>

                  <td
                    className="whitespace-nowrap px-3 py-4"
                    style={{ color: statusColor(item.status) }}
                  >
                    {statusLabels[item.status]}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="mt-5 flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm opacity-70">
          {number.format(filtered.length)} registros
          · Página {currentPage} de {pageCount}
        </p>

        <div className="flex gap-2">
          <button
            type="button"
            disabled={currentPage <= 1}
            onClick={() => setPage(currentPage - 1)}
            className="rounded-lg border px-4 py-2 disabled:opacity-40"
            style={{ borderColor: colors.border }}
          >
            Anterior
          </button>

          <button
            type="button"
            disabled={currentPage >= pageCount}
            onClick={() => setPage(currentPage + 1)}
            className="rounded-lg border px-4 py-2 disabled:opacity-40"
            style={{ borderColor: colors.border }}
          >
            Siguiente
          </button>
        </div>
      </div>
    </ChartPanel>
  );
}

export default function TargetsPage() {
  const { filters } = useDashboard();
  const { colors } = useTheme();

  const {
    data,
    isPending,
    isError,
    invalidRange,
    refetch,
  } = useTargetAnalytics(filters);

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
          role="status"
          className="animate-pulse py-20 text-center"
        >
          Cargando cumplimiento comercial...
        </div>
      </ChartPanel>
    );
  }

  if (isError || !data) {
    return (
      <ChartPanel title="Análisis no disponible">
        <p role="alert" style={{ color: colors.red }}>
          No fue posible consultar las metas.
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
      label: "Meta comercial comparable",
      value: summary.comparableStoreMonths > 0
        ? money(summary.totalTarget)
        : "N/D",
      color: colors.accent,
    },
    {
      label: "Ventas comparables",
      value: summary.comparableStoreMonths > 0
        ? money(summary.comparableSales)
        : "N/D",
      color: colors.blue,
    },
    {
      label: "Cumplimiento comercial",
      value: percentage(summary.achievement),
      color: summary.achievement === null
        ? colors.text
        : summary.achievement >= 100
          ? colors.green
          : colors.accent,
    },
    {
      label: "Brecha comercial",
      value: money(summary.gap),
      color: summary.gap === null
        ? colors.text
        : summary.gap >= 0
          ? colors.green
          : colors.red,
    },
    {
      label: "Tiendas que cumplen",
      value: number.format(summary.achievedStoreCount),
      color: colors.green,
    },
    {
      label: "Tiendas bajo la meta",
      value: number.format(summary.belowTargetStoreCount),
      color: colors.red,
    },
  ];

  const coverage = [
    {
      label: "Ventas totales del período",
      value: money(summary.totalSales),
    },
    {
      label: "Ventas sin meta válida",
      value: money(summary.salesWithoutTarget),
    },
    {
      label: "Tiendas con registros",
      value: number.format(summary.storeCount),
    },
    {
      label: "Tiendas sin meta comparable",
      value: number.format(summary.noTargetStoreCount),
    },
    {
      label: "Tiendas clasificadas como período parcial",
      value: number.format(summary.partialStoreCount),
    },
    {
      label: "Tienda-mes comparables",
      value: number.format(summary.comparableStoreMonths),
    },
    {
      label: "Tienda-mes sin meta válida",
      value: number.format(summary.missingTargetStoreMonths),
    },
    {
      label: "Tienda-mes parciales",
      value: number.format(summary.partialStoreMonths),
    },
  ];

  const monthlyOption: EChartsOption = {
    tooltip: {
      trigger: "axis",
      axisPointer: { type: "shadow" },
      valueFormatter: (value) =>
        value === null || value === undefined
          ? "N/D"
          : currency.format(Number(value)),
    },

    legend: {
      bottom: 0,
      textStyle: { color: colors.text },
    },

    grid: {
      left: 10,
      right: 20,
      top: 25,
      bottom: 65,
      containLabel: true,
    },

    xAxis: {
      type: "category",
      data: data.monthly.map((item) => item.month),
      axisLabel: { color: colors.text },
    },

    yAxis: {
      type: "value",
      axisLabel: {
        color: colors.text,
        formatter: (value: number) =>
          compact.format(value),
      },
      splitLine: {
        lineStyle: {
          color: colors.border,
          type: "dashed",
        },
      },
    },

    series: [
      {
        name: "Meta comparable",
        type: "bar",
        barMaxWidth: 35,
        itemStyle: {
          color: colors.accent,
          borderRadius: 4,
        },
        data: data.monthly.map((item) => item.target),
      },
      {
        name: "Ventas comparables",
        type: "bar",
        barMaxWidth: 35,
        itemStyle: {
          color: colors.blue,
          borderRadius: 4,
        },
        data: data.monthly.map((item) =>
          item.comparableStores > 0
            ? item.comparableSales
            : null
        ),
      },
    ],
  };

  const ranked = data.stores
    .filter((item) => item.achievement !== null)
    .sort(
      (a, b) =>
        (b.achievement ?? 0) - (a.achievement ?? 0) ||
        a.storeId.localeCompare(b.storeId)
    )
    .slice(0, 10);

  const rankingOption: EChartsOption = {
    tooltip: {
      trigger: "axis",
      axisPointer: { type: "shadow" },
      valueFormatter: (value) =>
        percentage(Number(value)),
    },

    grid: {
      left: 10,
      right: 35,
      top: 25,
      bottom: 30,
      containLabel: true,
    },

    xAxis: {
      type: "value",
      max: (extent) => Math.max(110, extent.max * 1.1),
      axisLabel: {
        color: colors.text,
        formatter: "{value} %",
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
      data: ranked.map(
        (item) => `${item.storeName} (${item.storeId})`
      ),
      axisLabel: {
        color: colors.text,
        width: 150,
        overflow: "truncate",
      },
    },

    series: [
      {
        name: "Cumplimiento",
        type: "bar",
        barMaxWidth: 28,

        data: ranked.map((item) => ({
          value: item.achievement,
          itemStyle: {
            color: item.status === "achieved"
              ? colors.green
              : colors.red,
            borderRadius: 4,
          },
        })),

        markLine: {
          silent: true,
          symbol: "none",
          lineStyle: {
            color: colors.accent,
            type: "dashed",
          },
          data: [{ xAxis: 100, name: "Objetivo" }],
          label: { formatter: "100 %" },
        },
      },
    ],
  };

  const distributionOption: EChartsOption = {
    tooltip: {
      trigger: "item",
      formatter: "{b}: {c} ({d}%)",
    },

    legend: {
      bottom: 0,
      type: "scroll",
      textStyle: { color: colors.text },
    },

    series: [
      {
        type: "pie",
        radius: ["45%", "72%"],
        center: ["50%", "43%"],
        stillShowZeroSum: false,
        label: { show: false },

        data: [
          {
            name: "Meta alcanzada",
            value: summary.achievedStoreCount,
            itemStyle: { color: colors.green },
          },
          {
            name: "Bajo la meta",
            value: summary.belowTargetStoreCount,
            itemStyle: { color: colors.red },
          },
          {
            name: "Sin meta comparable",
            value: summary.noTargetStoreCount,
            itemStyle: { color: "#95A5A6" },
          },
          {
            name: "Período parcial",
            value: summary.partialStoreCount,
            itemStyle: { color: colors.accent },
          },
        ],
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
          Metas y cumplimiento comercial
        </h2>

        <p className="mt-2 text-sm opacity-70">
          Fuente: API del Data Warehouse · COP.
          Comparación de ventas aprobadas con metas mensuales.
        </p>
      </div>

      {data.scope.hasPartialMonths && (
        <section
          role="status"
          className="rounded-xl border p-5"
          style={{
            borderColor: colors.accent,
            backgroundColor: colors.panel,
          }}
        >
          <p
            className="font-semibold"
            style={{ color: colors.accent }}
          >
            El rango contiene meses parciales
          </p>

          <p className="mt-2 text-sm">
            Las ventas parciales se conservan en los
            totales y en el detalle, pero no participan
            en el cálculo de cumplimiento.
            Las metas no se prorratean.
          </p>
        </section>
      )}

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

      <ChartPanel
        title="Cobertura de metas comerciales"
        description="Registros incluidos y excluidos de la comparación."
      >
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
          {coverage.map((item) => (
            <div
              key={item.label}
              className="rounded-lg border p-4"
              style={{ borderColor: colors.border }}
            >
              <p className="text-sm opacity-70">
                {item.label}
              </p>

              <p
                className="mt-2 break-words text-xl font-semibold"
                style={{ color: colors.heading }}
              >
                {item.value}
              </p>
            </div>
          ))}
        </div>
      </ChartPanel>

      {data.details.length === 0 ? (
        <ChartPanel title="Sin información comercial">
          No existen ventas ni metas registradas
          para los filtros seleccionados.
        </ChartPanel>
      ) : (
        <>
          {summary.comparableStoreMonths > 0 ? (
            <ChartPanel
              title="Evolución mensual de ventas y metas"
              description="Comparación de períodos completos con metas positivas."
            >
              <AnalyticsChart
                option={monthlyOption}
                height={400}
              />
            </ChartPanel>
          ) : (
            <ChartPanel title="Sin períodos comparables">
              No hay meses completos con metas válidas
              para calcular el cumplimiento.
            </ChartPanel>
          )}

          <div className="grid grid-cols-1 gap-6 xl:grid-cols-2">
            <ChartPanel
              title="Ranking de cumplimiento"
              description="Hasta diez tiendas con mayor cumplimiento comparable."
            >
              {ranked.length > 0 ? (
                <AnalyticsChart
                  option={rankingOption}
                  height={420}
                />
              ) : (
                <p className="py-12 text-center opacity-70">
                  No hay tiendas con cumplimiento comparable.
                </p>
              )}
            </ChartPanel>

            <ChartPanel
              title="Distribución del cumplimiento"
              description="Clasificación acumulada de las tiendas."
            >
              <AnalyticsChart
                option={distributionOption}
                height={420}
              />
            </ChartPanel>
          </div>

          <TargetTable
            key={JSON.stringify(filters)}
            details={data.details}
          />
        </>
      )}

      <ChartPanel title="Alcance de los indicadores">
        <div className="space-y-2 text-sm opacity-80">
          <p>
            Cumplimiento = ventas comparables / metas
            comparables × 100.
          </p>

          <p>
            Brecha comercial = ventas comparables
            menos metas comparables.
          </p>

          <p>
            Solo se comparan meses completos con metas
            positivas. Las metas nulas, iguales a cero
            o negativas no generan porcentajes.
          </p>

          <p>
            Una tienda puede cumplir en sus meses
            comparables y tener otros meses excluidos.
          </p>

          <p>
            Los indicadores tienda-mes representan
            combinaciones de tienda y período,
            no tiendas únicas.
          </p>

          <p>
            Seleccionar un mes completo no garantiza
            que todos sus datos hayan sido cargados
            en el Data Warehouse.
          </p>
        </div>
      </ChartPanel>
    </div>
  );
}
