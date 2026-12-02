"use client";

import type { EChartsOption } from "echarts";

import {
  ArrowRight,
  ArrowDown,
  ArrowLeft,
  Database,
  FolderDown,
  Layers,
  ShieldCheck,
  Server,
  RefreshCw,
  LayoutDashboard,
} from "lucide-react";

import ChartPanel from "@/components/dashboard/chart-panel";
import AnalyticsChart from "@/components/dashboard/analytics-chart";
import { useTheme } from "@/hooks/use-theme";
import { useLakehouseStatus } from "@/hooks/use-lakehouse-status";

const number = new Intl.NumberFormat("es-CO");

const dateTime = new Intl.DateTimeFormat("es-CO", {
  dateStyle: "medium",
  timeStyle: "medium",
  timeZone: "America/Bogota",
});

const architecture = [
  {
    name: "Fuentes",
    technology: "Neon OLTP + archivos",
    description: "Datos operacionales y catálogos.",
    icon: Database,
  },
  {
    name: "Landing",
    technology: "Amazon S3",
    description: "Conservación de datos originales.",
    icon: FolderDown,
  },
  {
    name: "Bronze",
    technology: "AWS Glue + Parquet",
    description: "Normalización y trazabilidad.",
    icon: Layers,
  },
  {
    name: "Silver",
    technology: "AWS Glue + PySpark",
    description: "Calidad y deduplicación.",
    icon: ShieldCheck,
  },
  {
    name: "Gold",
    technology: "Modelo dimensional",
    description: "Dimensiones y hechos.",
    icon: Layers,
  },
  {
    name: "Data Warehouse",
    technology: "Neon PostgreSQL",
    description: "Almacenamiento analítico.",
    icon: Database,
  },
  {
    name: "API REST",
    technology: "Python / AWS Lambda",
    description: "Consulta controlada de indicadores.",
    icon: Server,
  },
  {
    name: "Dashboard",
    technology: "Next.js + ECharts",
    description: "Visualización e inteligencia comercial.",
    icon: LayoutDashboard,
  },
];

function formatCount(value: number | null) {
  return value === null
    ? "N/D"
    : number.format(value);
}

export default function LakehousePage() {
  const { colors } = useTheme();

  const {
    data,
    isPending,
    isError,
    isFetching,
    refetch,
  } = useLakehouseStatus();

  const stageColors = [
    colors.blue,
    colors.text,
    "#CD8B52",
    "#95A5A6",
    colors.accent,
    colors.green,
    colors.purple,
    colors.blue,
  ];

  const summary = data?.summary;

  const fullyMatched = Boolean(
    summary &&
    summary.publicationCount > 0 &&
    summary.tableCount > 0 &&
    summary.matchingTables === summary.tableCount &&
    summary.mismatchedTables === 0 &&
    summary.unverifiedTables === 0
  );

  const matchRate = summary && summary.tableCount > 0
    ? 100 * summary.matchingTables / summary.tableCount
    : 0;

  const inventoryOption: EChartsOption = {
    tooltip: {
      trigger: "axis",
      axisPointer: { type: "shadow" },
    },
    legend: {
      bottom: 0,
      textStyle: { color: colors.text },
    },
    grid: {
      left: 10,
      right: 25,
      top: 20,
      bottom: 55,
      containLabel: true,
    },
    xAxis: {
      type: "value",
      minInterval: 1,
      axisLabel: { color: colors.text },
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
      data: data?.inventory.map(
        (item) => item.tableName
      ) ?? [],
      axisLabel: {
        color: colors.text,
        fontSize: 11,
      },
    },
    series: [
      {
        name: "Registros físicos",
        type: "bar",
        barMaxWidth: 18,
        itemStyle: { color: colors.blue },
        data: data?.inventory.map(
          (item) => item.rowCount
        ) ?? [],
      },
      {
        name: "Registros publicados",
        type: "bar",
        barMaxWidth: 18,
        itemStyle: { color: colors.accent },
        data: data?.inventory.map(
          (item) => item.publishedRows
        ) ?? [],
      },
    ],
  };

  const metrics = summary ? [
    {
      label: "Dimensiones",
      value: summary.dimensionCount,
      color: colors.blue,
    },
    {
      label: "Tablas de hechos",
      value: summary.factCount,
      color: colors.accent,
    },
    {
      label: "Registros físicos DW",
      value: summary.totalRows,
      color: colors.heading,
    },
    {
      label: "Publicaciones registradas",
      value: summary.publicationCount,
      color: colors.purple,
    },
    {
      label: "Tablas coincidentes",
      value: summary.matchingTables,
      color: colors.green,
    },
    {
      label: "Tablas con diferencias",
      value: summary.mismatchedTables,
      color: colors.red,
    },
  ] : [];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2
            className="text-2xl font-bold"
            style={{ color: colors.heading }}
          >
            Monitoreo del Lakehouse
          </h2>

          <p className="mt-2 text-sm opacity-70">
            Observabilidad, inventario y trazabilidad
            del Data Warehouse conectado.
          </p>
        </div>

        <button
          type="button"
          disabled={isFetching}
          onClick={() => refetch()}
          className="flex items-center gap-2 rounded-lg border px-4 py-2 disabled:opacity-50"
          style={{
            borderColor: colors.border,
            backgroundColor: colors.panel,
          }}
        >
          <RefreshCw
            size={16}
            className={isFetching ? "animate-spin" : ""}
          />
          {isFetching ? "Consultando..." : "Actualizar"}
        </button>
      </div>

      {isPending && (
        <ChartPanel title="Consultando Data Warehouse">
          <p role="status" className="animate-pulse py-12 text-center">
            Recuperando inventario y publicaciones...
          </p>
        </ChartPanel>
      )}

      {isError && (
        <ChartPanel title="Monitoreo no disponible">
          <p role="alert" style={{ color: colors.red }}>
            No fue posible consultar el estado actual
            del Data Warehouse. Intenta actualizar.
          </p>
        </ChartPanel>
      )}

      {data && summary && !isError && (
        <>
          <p className="text-sm opacity-70">
            Última consulta: {
              dateTime.format(new Date(data.checkedAt))
            } · Hora de Colombia
          </p>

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
                  {number.format(metric.value)}
                </p>
              </section>
            ))}
          </div>

          <ChartPanel
            title="Conciliación del inventario"
            description="Comparación de conteos físicos con la publicación más reciente registrada."
          >
            <div className="flex flex-wrap items-center justify-between gap-3">
              <p
                className="font-semibold"
                style={{
                  color: fullyMatched
                    ? colors.green
                    : summary.mismatchedTables > 0
                      ? colors.red
                      : colors.accent,
                }}
              >
                {fullyMatched
                  ? "Conteos conciliados"
                  : summary.mismatchedTables > 0
                    ? "Diferencias detectadas"
                    : "Verificación incompleta"}
              </p>

              <p className="text-2xl font-bold">
                {summary.publicationCount > 0
                  ? `${matchRate.toFixed(1)} %`
                  : "N/D"}
              </p>
            </div>

            <div
              className="mt-4 h-4 overflow-hidden rounded-full"
              style={{ backgroundColor: colors.border }}
            >
              <div
                className="h-full rounded-full transition-all"
                style={{
                  width: `${Math.min(100, matchRate)}%`,
                  backgroundColor: colors.green,
                }}
              />
            </div>

            <div className="mt-5 grid grid-cols-1 gap-3 sm:grid-cols-3">
              {[
                {
                  label: "Coincidentes",
                  value: summary.matchingTables,
                  color: colors.green,
                },
                {
                  label: "Con diferencias",
                  value: summary.mismatchedTables,
                  color: colors.red,
                },
                {
                  label: "Sin verificar",
                  value: summary.unverifiedTables,
                  color: colors.accent,
                },
              ].map((item) => (
                <div key={item.label}>
                  <p className="text-sm opacity-70">
                    {item.label}
                  </p>
                  <p
                    className="text-xl font-semibold"
                    style={{ color: item.color }}
                  >
                    {number.format(item.value)}
                  </p>
                </div>
              ))}
            </div>

            <p className="mt-5 text-xs opacity-70">
              La coincidencia de conteos no certifica
              la igualdad del contenido de los registros.
            </p>
          </ChartPanel>
        </>
      )}

      <ChartPanel
        title="Arquitectura del Lakehouse"
        description="Flujo lógico de la solución. No representa estados de ejecución en tiempo real."
      >
        <div className="grid grid-cols-1 gap-8 xl:grid-cols-4">
          {architecture.map((stage, index) => {
            const Icon = stage.icon;

            const desktopOrder = [
              "xl:col-start-1 xl:row-start-1",
              "xl:col-start-2 xl:row-start-1",
              "xl:col-start-3 xl:row-start-1",
              "xl:col-start-4 xl:row-start-1",
              "xl:col-start-4 xl:row-start-2",
              "xl:col-start-3 xl:row-start-2",
              "xl:col-start-2 xl:row-start-2",
              "xl:col-start-1 xl:row-start-2",
            ];

            return (
              <div
                key={stage.name}
                className={`relative rounded-xl border p-4 ${desktopOrder[index]}`}
                style={{
                  borderColor: colors.border,
                  backgroundColor: colors.panel,
                }}
              >
                <div className="flex items-center justify-between">
                  <Icon
                    size={28}
                    color={stageColors[index]}
                  />

                  <span className="text-xs opacity-60">
                    {String(index + 1).padStart(2, "0")}
                  </span>
                </div>

                <h3
                  className="mt-4 font-semibold"
                  style={{ color: stageColors[index] }}
                >
                  {stage.name}
                </h3>

                <p className="mt-1 text-xs font-medium">
                  {stage.technology}
                </p>

                <p className="mt-3 text-sm opacity-70">
                  {stage.description}
                </p>

                {index < 7 && (
                  <ArrowDown
                    aria-hidden="true"
                    size={22}
                    className="absolute -bottom-7 left-1/2 -translate-x-1/2 xl:hidden"
                    color={colors.accent}
                  />
                )}

                {index < 3 && (
                  <ArrowRight
                    aria-hidden="true"
                    size={22}
                    className="absolute -right-7 top-1/2 hidden -translate-y-1/2 xl:block"
                    color={colors.accent}
                  />
                )}

                {index === 3 && (
                  <ArrowDown
                    aria-hidden="true"
                    size={22}
                    className="absolute -bottom-7 left-1/2 hidden -translate-x-1/2 xl:block"
                    color={colors.accent}
                  />
                )}

                {index > 3 && index < 7 && (
                  <ArrowLeft
                    aria-hidden="true"
                    size={22}
                    className="absolute -left-7 top-1/2 hidden -translate-y-1/2 xl:block"
                    color={colors.accent}
                  />
                )}
              </div>
            );
          })}
        </div>
      </ChartPanel>

      <ChartPanel
        title="Evidencia histórica Bronze"
        description="Validación histórica documentada el 30 de noviembre de 2026."
      >
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
          {[
            {
              label: "Fuentes conciliadas",
              value: "17/17",
            },
            {
              label: "Registros históricos",
              value: number.format(3872647),
            },
            {
              label: "Diferencias de conteo",
              value: "0",
            },
          ].map((item) => (
            <div
              key={item.label}
              className="rounded-lg border p-4"
              style={{ borderColor: colors.border }}
            >
              <p className="text-sm opacity-70">
                {item.label}
              </p>

              <p
                className="mt-2 text-2xl font-bold"
                style={{ color: colors.accent }}
              >
                {item.value}
              </p>
            </div>
          ))}
        </div>

        <p className="mt-5 text-sm opacity-70">
          Evidencia estática de procesamiento histórico
          en AWS Glue y conciliación mediante Athena.
          No corresponde al inventario actual del DW.
        </p>

        <p className="mt-3 break-all font-mono text-xs opacity-70">
          docs/evidence/bronze_athena_20261130.json
        </p>
      </ChartPanel>

      {data && summary && !isError && (
        <>
          <ChartPanel
            title="Inventario por tabla"
            description="Registros físicos frente a los declarados en la auditoría."
          >
            <AnalyticsChart
              option={inventoryOption}
              height={560}
            />
          </ChartPanel>

          <ChartPanel title="Detalle del inventario dimensional">
            <div className="overflow-x-auto">
              <table className="w-full min-w-[800px] text-left text-sm">
                <thead>
                  <tr
                    className="border-b"
                    style={{
                      borderColor: colors.border,
                      color: colors.heading,
                    }}
                  >
                    {[
                      "Tabla",
                      "Tipo",
                      "Registros físicos",
                      "Publicados",
                      "Diferencia",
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
                  {data.inventory.map((item) => (
                    <tr
                      key={item.tableName}
                      className="border-b"
                      style={{ borderColor: colors.border }}
                    >
                      <td className="px-3 py-4 font-mono">
                        {item.tableName}
                      </td>

                      <td className="px-3 py-4">
                        {item.tableType === "dimension"
                          ? "Dimensión"
                          : "Hecho"}
                      </td>

                      <td className="px-3 py-4">
                        {formatCount(item.rowCount)}
                      </td>

                      <td className="px-3 py-4">
                        {formatCount(item.publishedRows)}
                      </td>

                      <td className="px-3 py-4">
                        {formatCount(item.difference)}
                      </td>

                      <td
                        className="whitespace-nowrap px-3 py-4"
                        style={{
                          color: item.matchesPublication === true
                            ? colors.green
                            : item.matchesPublication === false
                              ? colors.red
                              : colors.accent,
                        }}
                      >
                        {item.matchesPublication === true
                          ? "Coincidente"
                          : item.matchesPublication === false
                            ? "Diferencia"
                            : "Sin verificar"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </ChartPanel>

          <ChartPanel
            title="Publicaciones del Data Warehouse"
            description="Hasta diez publicaciones registradas en la auditoría."
          >
            {data.latestPublication ? (
              <div
                className="mb-5 rounded-lg border p-4"
                style={{ borderColor: colors.border }}
              >
                <p className="text-sm opacity-70">
                  Última publicación registrada
                </p>

                <p
                  className="mt-2 font-semibold"
                  style={{ color: colors.heading }}
                >
                  {dateTime.format(
                    new Date(data.latestPublication.publishedAt)
                  )}
                </p>

                <p className="mt-2 break-all font-mono text-xs">
                  {data.latestPublication.executionId}
                </p>
              </div>
            ) : (
              <p className="py-5 opacity-70">
                No hay publicaciones registradas.
              </p>
            )}

            <div className="space-y-3">
              {data.publications.map((item) => (
                <details
                  key={item.executionId}
                  className="rounded-lg border p-4"
                  style={{ borderColor: colors.border }}
                >
                  <summary className="cursor-pointer">
                    <span className="font-medium">
                      {dateTime.format(
                        new Date(item.publishedAt)
                      )}
                    </span>

                    <span className="ml-3 text-sm opacity-70">
                      {number.format(
                        Object.values(item.rowCounts).reduce(
                          (total, value) => total + value,
                          0
                        )
                      )} registros declarados
                    </span>
                  </summary>

                  <p className="my-4 break-all font-mono text-xs">
                    {item.executionId}
                  </p>

                  <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                    {Object.entries(item.rowCounts)
                      .sort(([a], [b]) => a.localeCompare(b))
                      .map(([table, rows]) => (
                        <div
                          key={table}
                          className="flex justify-between gap-3 text-sm"
                        >
                          <span className="font-mono text-xs">
                            {table}
                          </span>
                          <span>{number.format(rows)}</span>
                        </div>
                      ))}
                  </div>
                </details>
              ))}
            </div>
          </ChartPanel>

          <ChartPanel title="Configuración analítica">
            <p className="text-sm opacity-70">
              Estados de facturación aprobados en el
              entorno conectado:
            </p>

            <div className="mt-4 flex flex-wrap gap-2">
              {data.approvedSalesStates.length === 0 ? (
                <p style={{ color: colors.accent }}>
                  Sin política de ventas configurada.
                </p>
              ) : (
                data.approvedSalesStates.map((state) => (
                  <span
                    key={state}
                    className="rounded-lg border px-4 py-2 font-mono"
                    style={{
                      borderColor: colors.border,
                      color: colors.accent,
                    }}
                  >
                    {state}
                  </span>
                ))
              )}
            </div>

            <p className="mt-4 text-sm opacity-70">
              Esta configuración describe el entorno
              consultado y no certifica una política
              comercial de producción.
            </p>
          </ChartPanel>
        </>
      )}

      <ChartPanel title="Alcance del monitoreo">
        <div className="space-y-2 text-sm opacity-80">
          <p>
            El inventario y las publicaciones provienen
            de la API del Data Warehouse conectado.
          </p>

          <p>
            Las evidencias Bronze corresponden a una
            validación histórica documentada.
          </p>

          <p>
            La arquitectura representa el diseño del
            proyecto, no la ejecución actual de AWS.
          </p>

          <p>
            Los conteos no certifican integridad de
            contenido ni calidad completa de los datos.
          </p>

          <p>
            El monitoreo no utiliza filtros comerciales.
          </p>
        </div>
      </ChartPanel>
    </div>
  );
}
