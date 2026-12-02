"use client";

import type { EChartsOption } from "echarts";

import ChartPanel from "@/components/dashboard/chart-panel";
import AnalyticsChart from "@/components/dashboard/analytics-chart";
import ProductTable from "@/components/dashboard/product-table";
import { useDashboard } from "@/components/layout/dashboard-provider";
import { useTheme } from "@/hooks/use-theme";
import { useProductAnalytics } from "@/hooks/use-product-analytics";

const currency = new Intl.NumberFormat("es-CO", {
  style: "currency",
  currency: "COP",
  maximumFractionDigits: 2,
});

const compact = new Intl.NumberFormat("es-CO", {
  notation: "compact",
  maximumFractionDigits: 1,
});

const number = new Intl.NumberFormat("es-CO", {
  maximumFractionDigits: 3,
});

const segmentLabels = {
  private: "Marca propia",
  other: "Otras marcas",
  unknown: "Sin clasificación",
};

export default function ProductsPage() {
  const { filters } = useDashboard();
  const { colors } = useTheme();

  const {
    data,
    isPending,
    isError,
    invalidRange,
    refetch,
  } = useProductAnalytics(filters);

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
          Cargando rendimiento de productos...
        </div>
      </ChartPanel>
    );
  }

  if (isError || !data) {
    return (
      <ChartPanel title="Análisis no disponible">
        <p role="alert" style={{ color: colors.red }}>
          No fue posible consultar los productos.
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
      label: "Importe de ventas",
      value: currency.format(summary.sales),
      color: colors.accent,
    },
    {
      label: "Unidades vendidas (UND)",
      value: number.format(summary.units),
      color: colors.blue,
    },
    {
      label: "Productos vendidos",
      value: number.format(summary.productCount),
      color: colors.green,
    },
    {
      label: "Unidades por ticket (UND)",
      value: number.format(summary.unitsPerTicket),
      color: colors.purple,
    },
    {
      label: "Ventas de marca propia",
      value: currency.format(summary.privateLabelSales),
      color: colors.accent,
    },
    {
      label: "Participación marca propia",
      value: summary.privateLabelShare === null
        ? "N/D"
        : `${number.format(summary.privateLabelShare)} %`,
      color: colors.blue,
    },
  ];

  function ranking(
    items: { name: string; sales: number }[],
    color: string
  ): EChartsOption {
    const top = [...items]
      .sort((a, b) =>
        b.sales - a.sales ||
        a.name.localeCompare(b.name)
      )
      .slice(0, 10);

    return {
      color: [color],

      tooltip: {
        trigger: "axis",
        axisPointer: { type: "shadow" },
        valueFormatter: (value) =>
          currency.format(Number(value)),
      },

      grid: {
        left: 10,
        right: 30,
        top: 15,
        bottom: 25,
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
        data: top.map((item) => item.name),
        axisLabel: {
          color: colors.text,
          width: 145,
          overflow: "truncate",
        },
      },

      series: [
        {
          name: "Importe",
          type: "bar",
          barMaxWidth: 28,
          itemStyle: {
            borderRadius: 4,
          },
          data: top.map((item) => item.sales),
        },
      ],
    };
  }

  const categoryOption = ranking(
    data.categories.map((item) => ({
      name: `${item.category} (${item.categoryCode ?? "N/D"})`,
      sales: item.sales,
    })),
    colors.accent
  );

  const brandOption = ranking(
    data.brands.map((item) => ({
      name: `${item.brand} (${item.brandCode ?? "N/D"})`,
      sales: item.sales,
    })),
    colors.green
  );

  const productOption = ranking(
    data.products.map((item) => ({
      name: `${item.productName} (${item.sku})`,
      sales: item.sales,
    })),
    colors.blue
  );

  const labelColors = {
    private: colors.accent,
    other: colors.blue,
    unknown: colors.purple,
  };

  const canShowPie =
    summary.sales > 0 &&
    data.privateLabels.every((item) => item.sales >= 0);

  const privateLabelOption: EChartsOption = {
    tooltip: {
      trigger: "item",
      valueFormatter: (value) =>
        currency.format(Number(value)),
    },

    legend: {
      bottom: 0,
      textStyle: { color: colors.text },
    },

    series: [
      {
        name: "Importe por tipo de marca",
        type: "pie",
        radius: ["45%", "72%"],
        center: ["50%", "44%"],
        stillShowZeroSum: false,

        label: {
          show: false,
        },

        emphasis: {
          label: {
            show: true,
            formatter: "{d}%",
            fontWeight: "bold",
          },
        },

        data: data.privateLabels.map((item) => ({
          name: segmentLabels[item.segment],
          value: item.sales,
          itemStyle: {
            color: labelColors[item.segment],
          },
        })),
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
          Rendimiento comercial de productos
        </h2>

        <p className="mt-2 text-sm opacity-70">
          Fuente: API del Data Warehouse · COP.
          Importes calculados desde el detalle de facturas.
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

      {summary.productCount === 0 ? (
        <ChartPanel title="Sin productos vendidos">
          No existen detalles de venta para los filtros
          seleccionados.
        </ChartPanel>
      ) : (
        <>
          <div className="grid grid-cols-1 gap-6 xl:grid-cols-2">
            <ChartPanel
              title="Ventas por categoría"
              description="Diez categorías con mayor importe."
            >
              <AnalyticsChart
                option={categoryOption}
                height={380}
              />
            </ChartPanel>

            <ChartPanel
              title="Participación por tipo de marca"
              description="Marca propia, otras marcas y productos sin clasificación."
            >
              {canShowPie ? (
                <AnalyticsChart
                  option={privateLabelOption}
                  height={380}
                />
              ) : (
                <AnalyticsChart
                  option={ranking(
                    data.privateLabels.map((item) => ({
                      name: segmentLabels[item.segment],
                      sales: item.sales,
                    })),
                    colors.accent
                  )}
                  height={380}
                />
              )}
            </ChartPanel>

            <ChartPanel
              title="Productos con mayor importe"
              description="Diez productos ordenados por ventas."
            >
              <AnalyticsChart
                option={productOption}
                height={380}
              />
            </ChartPanel>

            <ChartPanel
              title="Ranking de marcas"
              description="Diez marcas con mayor importe."
            >
              <AnalyticsChart
                option={brandOption}
                height={380}
              />
            </ChartPanel>
          </div>

          <ChartPanel
            title="Cantidades comercializadas"
            description="Las cantidades se presentan por separado según su unidad de medida."
          >
            <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
              {data.quantities.map((item) => (
                <div
                  key={item.unitOfMeasure ?? "__unknown__"}
                  className="rounded-lg border p-4"
                  style={{ borderColor: colors.border }}
                >
                  <p className="text-sm opacity-70">
                    {item.unitOfMeasure ?? "Sin unidad"}
                  </p>

                  <p
                    className="mt-2 text-2xl font-bold"
                    style={{ color: colors.blue }}
                  >
                    {number.format(item.quantity)}
                  </p>
                </div>
              ))}
            </div>
          </ChartPanel>

          <ChartPanel
            title="Detalle del rendimiento por producto"
            description="Consulta, busca y ordena los productos comercializados."
          >
            <ProductTable
              key={JSON.stringify(filters)}
              products={data.products}
            />
          </ChartPanel>

          <ChartPanel title="Alcance de los indicadores">
            <div className="space-y-2 text-sm opacity-80">
              <p>
                Facturas con detalles:{" "}
                {number.format(summary.invoiceCount)}.
              </p>

              <p>
                Los importes corresponden a la suma
                de total_linea de facturas aprobadas.
              </p>

              <p>
                Las unidades por ticket consideran
                únicamente cantidades UND, divididas
                entre las facturas con detalles.
              </p>

              <p>
                Las cantidades de distintas unidades
                de medida no deben sumarse entre sí.
                Los conteos de facturas por producto
                tampoco son aditivos.
              </p>
            </div>
          </ChartPanel>
        </>
      )}
    </div>
  );
}
