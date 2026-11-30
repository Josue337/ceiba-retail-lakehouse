"use client";

import {
  LineChart,
  Line,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
} from "recharts";

import type { ThemeColors } from "@/lib/themes";

interface SalesChartsProps {
  monthlySales: {
    month: string;
    sales: number;
  }[];
  citySales: {
    city: string;
    sales: number;
  }[];
  colors: ThemeColors;
}

const currency = new Intl.NumberFormat("es-CO", {
  style: "currency",
  currency: "COP",
  maximumFractionDigits: 0,
});

export default function SalesCharts({
  monthlySales,
  citySales,
  colors,
}: SalesChartsProps) {
  const panelStyle = {
    backgroundColor: colors.panel,
    borderColor: colors.border,
  };

  const tooltipStyle = {
    backgroundColor: colors.panel,
    borderColor: colors.border,
    borderRadius: "8px",
    color: colors.text,
  };

  if (monthlySales.length === 0) {
    return (
      <section
        className="mt-6 rounded-xl border p-12 text-center"
        style={panelStyle}
      >
        <h3
          className="text-lg font-semibold"
          style={{ color: colors.accent }}
        >
          No se encontraron ventas
        </h3>
        <p className="mt-2 text-sm">
          Modifica los filtros para consultar otros datos.
        </p>
      </section>
    );
  }

  return (
    <div className="mt-8 grid grid-cols-1 gap-6 lg:grid-cols-2">
      <article
        className="min-w-0 rounded-xl border p-6"
        style={panelStyle}
      >
        <h3
          className="mb-6 text-lg font-semibold"
          style={{ color: colors.heading }}
        >
          Evolución mensual de ventas
        </h3>

        <ResponsiveContainer width="100%" height={300}>
          <LineChart data={monthlySales}>
            <CartesianGrid
              stroke={colors.border}
              strokeDasharray="3 3"
            />
            <XAxis
              dataKey="month"
              stroke={colors.text}
              fontSize={12}
            />
            <YAxis
              stroke={colors.text}
              fontSize={12}
              tickFormatter={(value) =>
                `${value / 1000000}M`
              }
            />
            <Tooltip
              contentStyle={tooltipStyle}
              labelStyle={{ color: colors.text }}
              formatter={(value) =>
                currency.format(Number(value))
              }
            />
            <Line
              type="monotone"
              dataKey="sales"
              name="Ventas"
              stroke={colors.accent}
              strokeWidth={3}
              dot={{ r: 5 }}
            />
          </LineChart>
        </ResponsiveContainer>
      </article>

      <article
        className="min-w-0 rounded-xl border p-6"
        style={panelStyle}
      >
        <h3
          className="mb-6 text-lg font-semibold"
          style={{ color: colors.heading }}
        >
          Ventas por ciudad
        </h3>

        <ResponsiveContainer width="100%" height={300}>
          <BarChart
            data={citySales}
            layout="vertical"
            margin={{ left: 10, right: 15 }}
          >
            <CartesianGrid
              stroke={colors.border}
              strokeDasharray="3 3"
            />
            <XAxis
              type="number"
              stroke={colors.text}
              fontSize={12}
              tickFormatter={(value) =>
                `${value / 1000000}M`
              }
            />
            <YAxis
              type="category"
              dataKey="city"
              stroke={colors.text}
              fontSize={12}
              width={100}
            />
            <Tooltip
              contentStyle={tooltipStyle}
              labelStyle={{ color: colors.text }}
              cursor={{ fill: colors.border }}
              formatter={(value) =>
                currency.format(Number(value))
              }
            />
            <Bar
              dataKey="sales"
              name="Ventas"
              fill={colors.blue}
              radius={[0, 5, 5, 0]}
            />
          </BarChart>
        </ResponsiveContainer>
      </article>
    </div>
  );
}
