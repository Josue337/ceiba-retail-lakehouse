"use client";

import type { EChartsOption } from "echarts";

import ChartPanel from "@/components/dashboard/chart-panel";
import AnalyticsChart from "@/components/dashboard/analytics-chart";
import { useDashboard } from "@/components/layout/dashboard-provider";
import { useTheme } from "@/hooks/use-theme";
import { usePaymentAnalytics } from "@/hooks/use-payment-analytics";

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

export default function PaymentsPage() {
  const { filters } = useDashboard();
  const { colors } = useTheme();

  const {
    data,
    isPending,
    isError,
    invalidRange,
    refetch,
  } = usePaymentAnalytics(filters);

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
          Cargando información de pagos...
        </div>
      </ChartPanel>
    );
  }

  if (isError || !data) {
    return (
      <ChartPanel title="Análisis no disponible">
        <p role="alert" style={{ color: colors.red }}>
          No fue posible consultar los pagos.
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
  const reconciliation = data.reconciliation;

  const palette = [
    colors.accent,
    colors.blue,
    colors.green,
    colors.purple,
    colors.red,
    "#95A5A6",
    "#26A69A",
  ];

  const methods = [...data.methods].sort(
    (a, b) =>
      b.amount - a.amount ||
      a.code.localeCompare(b.code)
  );

  const methodColors = new Map(
    methods.map((method, index) => [
      method.code,
      palette[index % palette.length],
    ])
  );

  const metrics = [
    {
      label: "Importe total pagado",
      value: currency.format(summary.totalAmount),
      color: colors.accent,
    },
    {
      label: "Operaciones de pago",
      value: number.format(summary.paymentCount),
      color: colors.blue,
    },
    {
      label: "Medios utilizados",
      value: number.format(summary.methodCount),
      color: colors.green,
    },
    {
      label: "Importe promedio por pago",
      value: currency.format(summary.averagePayment),
      color: colors.purple,
    },
    {
      label: "Facturas con pagos mixtos",
      value: number.format(summary.mixedInvoiceCount),
      color: colors.accent,
    },
    {
      label: "Medio de pago principal",
      value: summary.mainMethod?.name ?? "N/D",
      color: colors.blue,
    },
  ];

  const canShowPie =
    summary.totalAmount > 0 &&
    methods.every((method) => method.amount >= 0);

  const reconciled =
    reconciliation.invoiceCount > 0 &&
    reconciliation.difference === 0 &&
    reconciliation.missingPaymentCount === 0 &&
    reconciliation.mismatchedInvoiceCount === 0;

  const reconciliationStatus =
    reconciliation.invoiceCount === 0
      ? "Sin facturas para conciliar"
      : reconciled
        ? "Conciliación correcta"
        : "Se detectaron diferencias";

  const reconciliationColor =
    reconciliation.invoiceCount === 0
      ? colors.text
      : reconciled
        ? colors.green
        : colors.red;

  const rankingOption: EChartsOption = {
    tooltip: {
      trigger: "axis",
      axisPointer: { type: "shadow" },
      valueFormatter: (value) =>
        currency.format(Number(value)),
    },

    grid: {
      left: 10,
      right: 25,
      top: 20,
      bottom: 30,
      containLabel: true,
    },

    xAxis: {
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

    yAxis: {
      type: "category",
      inverse: true,
      data: methods.map(
        (method) => `${method.name} (${method.code})`
      ),
      axisLabel: {
        color: colors.text,
        width: 140,
        overflow: "truncate",
      },
    },

    series: [
      {
        name: "Importe pagado",
        type: "bar",
        barMaxWidth: 30,
        data: methods.map((method) => ({
          value: method.amount,
          itemStyle: {
            color: methodColors.get(method.code),
            borderRadius: 4,
          },
        })),
      },
    ],
  };

  const distributionOption: EChartsOption = {
    tooltip: {
      trigger: "item",
      valueFormatter: (value) =>
        currency.format(Number(value)),
    },

    legend: {
      bottom: 0,
      type: "scroll",
      textStyle: { color: colors.text },
    },

    series: [
      {
        name: "Medios de pago",
        type: "pie",
        radius: ["45%", "72%"],
        center: ["50%", "43%"],
        stillShowZeroSum: false,
        label: { show: false },

        emphasis: {
          label: {
            show: true,
            formatter: "{d}%",
            fontWeight: "bold",
          },
        },

        data: methods.map((method) => ({
          name: `${method.name} (${method.code})`,
          value: method.amount,
          itemStyle: {
            color: methodColors.get(method.code),
          },
        })),
      },
    ],
  };

  const months = [
    ...new Set(data.monthly.map((item) => item.month)),
  ].sort();

  const monthlyAmounts = new Map(
    data.monthly.map((item) => [
      `${item.month}:${item.code}`,
      item.amount,
    ])
  );

  const monthlyOption: EChartsOption = {
    tooltip: {
      trigger: "axis",
      valueFormatter: (value) =>
        currency.format(Number(value)),
    },

    legend: {
      bottom: 0,
      type: "scroll",
      textStyle: { color: colors.text },
    },

    grid: {
      left: 10,
      right: 25,
      top: 25,
      bottom: 65,
      containLabel: true,
    },

    xAxis: {
      type: "category",
      data: months,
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

    series: methods.map((method) => ({
      name: `${method.name} (${method.code})`,
      type: "line",
      symbol: "circle",
      symbolSize: 7,
      lineStyle: {
        width: 3,
        color: methodColors.get(method.code),
      },
      itemStyle: {
        color: methodColors.get(method.code),
      },
      data: months.map(
        (month) =>
          monthlyAmounts.get(
            `${month}:${method.code}`
          ) ?? 0
      ),
    })),
  };

  const reconciliationMetrics = [
    {
      label: "Importe facturado",
      value: currency.format(
        reconciliation.invoiceAmount
      ),
    },
    {
      label: "Importe pagado",
      value: currency.format(
        reconciliation.paymentAmount
      ),
    },
    {
      label: "Diferencia: pagos menos facturas",
      value: currency.format(
        reconciliation.difference
      ),
    },
    {
      label: "Facturas aprobadas",
      value: number.format(
        reconciliation.invoiceCount
      ),
    },
    {
      label: "Facturas sin pagos",
      value: number.format(
        reconciliation.missingPaymentCount
      ),
    },
    {
      label: "Facturas con diferencias",
      value: number.format(
        reconciliation.mismatchedInvoiceCount
      ),
    },
  ];

  return (
    <div className="space-y-6">
      <div>
        <h2
          className="text-2xl font-bold"
          style={{ color: colors.heading }}
        >
          Análisis de medios de pago
        </h2>

        <p className="mt-2 text-sm opacity-70">
          Fuente: API del Data Warehouse · COP.
          Pagos asociados a facturas aprobadas.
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

      <ChartPanel
        title="Conciliación financiera"
        description="Comparación entre las facturas aprobadas y sus pagos registrados."
      >
        <p
          role="status"
          className="mb-5 font-semibold"
          style={{ color: reconciliationColor }}
        >
          {reconciliationStatus}
        </p>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
          {reconciliationMetrics.map((metric) => (
            <div
              key={metric.label}
              className="rounded-lg border p-4"
              style={{ borderColor: colors.border }}
            >
              <p className="text-sm opacity-70">
                {metric.label}
              </p>

              <p
                className="mt-2 break-words text-xl font-bold"
                style={{ color: colors.heading }}
              >
                {metric.value}
              </p>
            </div>
          ))}
        </div>
      </ChartPanel>

      {summary.paymentCount === 0 ? (
        <ChartPanel title="Sin operaciones de pago">
          No existen pagos registrados para los filtros
          seleccionados.
        </ChartPanel>
      ) : (
        <>
          <div className="grid grid-cols-1 gap-6 xl:grid-cols-2">
            <ChartPanel
              title="Participación por medio de pago"
              description={
                canShowPie
                  ? "Distribución del importe total pagado."
                  : "Importes por medio; la distribución circular no es aplicable."
              }
            >
              <AnalyticsChart
                option={
                  canShowPie
                    ? distributionOption
                    : rankingOption
                }
                height={380}
              />
            </ChartPanel>

            <ChartPanel
              title="Ranking de medios de pago"
              description="Medios ordenados por importe registrado."
            >
              <AnalyticsChart
                option={rankingOption}
                height={380}
              />
            </ChartPanel>
          </div>

          <ChartPanel
            title="Evolución mensual de pagos"
            description="Importes por medio de pago según el mes de la factura."
          >
            <AnalyticsChart
              option={monthlyOption}
              height={400}
            />
          </ChartPanel>

          <ChartPanel
            title="Detalle por medio de pago"
            description="Importes, operaciones, facturas y participación."
          >
            <div className="overflow-x-auto">
              <table className="w-full min-w-[950px] text-left text-sm">
                <thead>
                  <tr
                    className="border-b"
                    style={{
                      borderColor: colors.border,
                      color: colors.heading,
                    }}
                  >
                    {[
                      "Código",
                      "Medio de pago",
                      "Tipo",
                      "Operaciones",
                      "Facturas",
                      "Importe",
                      "Promedio",
                      "Participación",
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
                  {methods.map((method) => (
                    <tr
                      key={method.code}
                      className="border-b"
                      style={{
                        borderColor: colors.border,
                      }}
                    >
                      <td className="px-3 py-4 font-mono">
                        {method.code}
                      </td>

                      <td className="px-3 py-4 font-semibold">
                        {method.name}
                      </td>

                      <td className="px-3 py-4">
                        {method.type}
                      </td>

                      <td className="px-3 py-4">
                        {number.format(
                          method.paymentCount
                        )}
                      </td>

                      <td className="px-3 py-4">
                        {number.format(
                          method.invoiceCount
                        )}
                      </td>

                      <td
                        className="whitespace-nowrap px-3 py-4 font-semibold"
                        style={{ color: colors.accent }}
                      >
                        {currency.format(method.amount)}
                      </td>

                      <td className="whitespace-nowrap px-3 py-4">
                        {currency.format(
                          method.averagePayment
                        )}
                      </td>

                      <td className="px-3 py-4">
                        {method.share === null
                          ? "N/D"
                          : `${number.format(method.share)} %`}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </ChartPanel>
        </>
      )}

      <ChartPanel title="Alcance de los indicadores">
        <div className="space-y-2 text-sm opacity-80">
          <p>
            Facturas con pagos registrados:{" "}
            {number.format(summary.invoiceCount)}.
          </p>

          <p>
            Una factura puede contener varias operaciones
            y diferentes medios de pago.
          </p>

          <p>
            Los pagos mixtos corresponden a facturas
            con dos o más medios diferentes.
          </p>

          <p>
            Los conteos de facturas por medio de pago
            no deben sumarse entre sí.
          </p>

          <p>
            La evolución mensual utiliza la fecha
            de la factura, no una fecha independiente
            de liquidación financiera.
          </p>

          <p>
            Los importes corresponden a pagos registrados
            y no certifican la liquidación bancaria.
          </p>
        </div>
      </ChartPanel>
    </div>
  );
}
