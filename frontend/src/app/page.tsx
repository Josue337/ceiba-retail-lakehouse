"use client";

import { describeQueryError } from "@/lib/dashboard-api";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useCallback, useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import type { EChartsOption } from "echarts";
import { DollarSign, Receipt, ShoppingCart, Target, Users } from "lucide-react";

import AnalyticsChart from "@/components/dashboard/analytics-chart";
import ChartPanel from "@/components/dashboard/chart-panel";
import { useDashboard } from "@/components/layout/dashboard-provider";
import { customerAnalyticsOptions } from "@/hooks/use-customer-analytics";
import { useDashboardCatalog } from "@/hooks/use-dashboard-catalog";
import { geographicAnalyticsOptions } from "@/hooks/use-geographic-analytics";
import { paymentAnalyticsOptions } from "@/hooks/use-payment-analytics";
import { productAnalyticsOptions } from "@/hooks/use-product-analytics";
import { useSalesSummary } from "@/hooks/use-sales-summary";
import { targetAnalyticsOptions } from "@/hooks/use-target-analytics";
import { temporalAnalyticsOptions } from "@/hooks/use-temporal-analytics";
import { useTheme } from "@/hooks/use-theme";
import { aggregateMunicipalities, hasCoordinates } from "@/lib/geographic-analytics";

const GeographicMap = dynamic(
  () => import("@/components/dashboard/geographic-map"),
  { ssr: false, loading: () => <p role="status">Cargando mapa…</p> }
);

const currency = new Intl.NumberFormat("es-CO", {
  style: "currency",
  currency: "COP",
  maximumFractionDigits: 2,
});
const integer = new Intl.NumberFormat("es-CO");
const compact = new Intl.NumberFormat("es-CO", {
  notation: "compact",
  maximumFractionDigits: 1,
});
const decimal = new Intl.NumberFormat("es-CO", { maximumFractionDigits: 1 });
const money = (value: number) => currency.format(value);
const count = (value: number) => integer.format(value);
const percent = (value: number) => `${decimal.format(value)} %`;

type QueryStatus = {
  isPending: boolean;
  isError: boolean;
  error: unknown;
  isFetching: boolean;
  refetch: () => unknown;
};

function OverviewPanel({
  title, description, href, query, empty, emptyMessage, wide, children, panel, enabled = true, onDemand,
}: {
  title: string;
  description: string;
  href: string;
  query: QueryStatus;
  empty: boolean;
  emptyMessage: string;
  wide?: boolean;
  panel?: string;
  enabled?: boolean;
  onDemand?: () => void;
  children: ReactNode;
}) {
  return (
    <ChartPanel
      title={title}
      description={description}
      panelKey={panel}
      className={wide ? "overview-panel overview-panel--wide" : "overview-panel"}
    >
      {!enabled && query.isPending ? (
        <div className="overview-state overview-placeholder">
          {onDemand && <button type="button" className="report-reset" onClick={onDemand}>Consultar productos</button>}
        </div>
      ) : query.isPending ? (
        <p className="overview-state overview-placeholder" role="status">Consultando datos…</p>
      ) : query.isError ? (
        <div className="overview-state">
          <p role="alert">{describeQueryError(query.error)}</p>
          <button
            type="button"
            className="report-reset"
            disabled={query.isFetching}
            onClick={() => query.refetch()}
          >
            Reintentar
          </button>
        </div>
      ) : empty ? (
        <p className="overview-state">{emptyMessage}</p>
      ) : children}
      <Link className="overview-detail" href={href} aria-label={`Ver detalle de ${title}`}>
        Ver detalle <span aria-hidden="true">↗</span>
      </Link>
    </ChartPanel>
  );
}

export default function OverviewPage() {
  const { filters, setFilters } = useDashboard();
  const { colors } = useTheme();
  const catalog = useDashboardCatalog();
  const summary = useSalesSummary(filters);
  const [visible, setVisible] = useState<ReadonlySet<string>>(() => new Set());
  const [productsRequested, setProductsRequested] = useState(false);
  const observePanels = useCallback((grid: HTMLDivElement | null) => {
    if (!grid) return;
    const observer = new IntersectionObserver((entries) => {
      setVisible((previous) => {
        const next = new Set(previous);
        for (const entry of entries) {
          const key = (entry.target as HTMLElement).dataset.reportPanel;
          if (!key) continue;
          if (entry.isIntersecting) next.add(key);
          else next.delete(key);
        }
        return next;
      });
    });
    for (const panel of grid.querySelectorAll("[data-report-panel]")) observer.observe(panel);
    return () => observer.disconnect();
  }, []);
  const invalidRange = Boolean(filters.startDate && filters.endDate && filters.startDate > filters.endDate);
  const ready = !invalidRange && summary.isFetched;
  const temporalEnabled = ready && visible.has("temporal");
  const geographyEnabled = ready && ["city", "store", "map"].some((panel) => visible.has(panel));
  const customersEnabled = ready && visible.has("customers");
  const productsEnabled = ready && productsRequested && visible.has("products");
  const paymentsEnabled = ready && visible.has("payments");
  const temporal = useQuery({ ...temporalAnalyticsOptions(filters), enabled: temporalEnabled });
  const geography = useQuery({ ...geographicAnalyticsOptions(filters), enabled: geographyEnabled });
  const customers = useQuery({ ...customerAnalyticsOptions(filters), enabled: customersEnabled });
  const products = useQuery({ ...productAnalyticsOptions(filters), enabled: productsEnabled });
  const payments = useQuery({ ...paymentAnalyticsOptions(filters), enabled: paymentsEnabled });
  const targets = useQuery({ ...targetAnalyticsOptions(filters), enabled: ready });

  if (invalidRange) {
    return <p role="alert" className="report-panel">Corrige el rango de fechas para consultar el tablero.</p>;
  }

  const indicators = summary.data;
  const hasInvoices = indicators && indicators.invoiceCount > 0;
  const achievement = targets.data?.summary.achievement;
  const cards = [
    { title: "Ventas totales", value: hasInvoices ? money(indicators.totalSales) : "Sin facturas", icon: DollarSign, query: summary },
    { title: "Facturas", value: hasInvoices ? count(indicators.invoiceCount) : "Sin facturas", icon: Receipt, query: summary },
    { title: "Clientes únicos", value: hasInvoices ? count(indicators.customerCount) : "Sin facturas", icon: Users, query: summary },
    { title: "Ticket promedio", value: hasInvoices ? money(indicators.averageTicket) : "Sin facturas", icon: ShoppingCart, query: summary },
    { title: "Cumplimiento de metas", value: achievement == null ? undefined : percent(achievement), icon: Target, query: targets },
  ];

  const sameMonth = Boolean(filters.startDate && filters.endDate &&
    filters.startDate.slice(0, 7) === filters.endDate.slice(0, 7));
  const trend = (sameMonth
    ? (temporal.data?.daily ?? []).map(({ date, sales }) => ({ period: date, sales }))
    : (temporal.data?.monthly ?? []).map(({ month, sales }) => ({ period: month, sales }))
  ).sort((a, b) => a.period.localeCompare(b.period));

  const stores = geography.data?.stores ?? [];
  const municipalities = aggregateMunicipalities(stores);
  const cityRanking = municipalities.slice(0, 5);
  const storeRanking = [...stores].sort((a, b) => b.sales - a.sales).slice(0, 5);
  const selectableCities = new Set(catalog.data?.cities);
  const selectableStores = new Set(catalog.data?.stores.map(({ id }) => id));
  const citySelection = !filters.city && !filters.storeId &&
    cityRanking.some(({ city }) => city !== null && selectableCities.has(city));
  const storeSelection = !filters.storeId && storeRanking.some(({ storeId }) => selectableStores.has(storeId));
  const productRanking = [...(products.data?.products ?? [])].sort((a, b) => b.sales - a.sales).slice(0, 5);
  const paymentMethods = [...(payments.data?.methods ?? [])].sort((a, b) => b.amount - a.amount);
  const frequency = customers.data?.frequency ?? [];
  const monthlyTargets = [...(targets.data?.monthly ?? [])].sort((a, b) => a.month.localeCompare(b.month));
  const comparableTargets = monthlyTargets.map((month) => month.partialMonth ? null : month.achievement);

  const axisLabel = { color: colors.text, fontSize: 10 };
  const grid = { left: 9, right: 14, top: 10, bottom: 12, containLabel: true };
  const valueAxis = {
    type: "value" as const,
    axisLabel: { ...axisLabel, formatter: (value: number) => compact.format(value) },
    splitLine: { lineStyle: { color: colors.border } },
  };

  function ranking(labels: string[], values: number[], metric: string, color: string, selectable = false): EChartsOption {
    return {
      grid,
      tooltip: { trigger: "axis", confine: true, valueFormatter: (value) => money(Number(value)) },
      xAxis: valueAxis,
      yAxis: {
        type: "category", inverse: true, data: labels,
        axisLabel: { ...axisLabel, width: 104, overflow: "truncate", interval: 0 },
      },
      series: [{
        name: metric, type: "bar", data: values, barMaxWidth: 18,
        cursor: selectable ? "pointer" : "default",
        itemStyle: { color, borderRadius: 2 },
      }],
    };
  }

  const salesTrend: EChartsOption = {
    grid,
    xAxis: { type: "category", data: trend.map(({ period }) => period), axisLabel: { ...axisLabel, hideOverlap: true } },
    yAxis: valueAxis,
    tooltip: { trigger: "axis", confine: true, valueFormatter: (value) => money(Number(value)) },
    series: [{
      name: "Ventas", type: "line", data: trend.map(({ sales }) => sales), symbolSize: 5,
      itemStyle: { color: colors.blue }, areaStyle: { color: colors.blue, opacity: 0.12 },
    }],
  };

  const paymentDistribution: EChartsOption = {
    color: [colors.blue, colors.green, colors.purple, colors.accent, colors.red],
    tooltip: { trigger: "item", confine: true, valueFormatter: (value) => money(Number(value)) },
    legend: { bottom: 0, type: "scroll", textStyle: { color: colors.text, fontSize: 10 } },
    series: [{
      name: "Importe por medio", type: "pie", radius: ["36%", "69%"], center: ["50%", "44%"],
      label: { show: false }, stillShowZeroSum: false,
      data: paymentMethods.map(({ code, name, amount }) => ({ name: `${name} (${code})`, value: amount })),
    }],
  };

  const customerFrequency: EChartsOption = {
    grid,
    xAxis: { type: "category", data: frequency.map(({ segment }) => segment), axisLabel },
    yAxis: { ...valueAxis, minInterval: 1 },
    tooltip: { trigger: "axis", confine: true, valueFormatter: (value) => count(Number(value)) },
    series: [{
      name: "Clientes", type: "bar", barMaxWidth: 24, itemStyle: { color: colors.purple },
      data: frequency.map(({ customerCount }) => customerCount),
    }],
  };

  const targetTrend: EChartsOption = {
    grid: { ...grid, bottom: 31, top: 14 },
    legend: { bottom: 0, textStyle: { color: colors.text, fontSize: 10 } },
    xAxis: {
      type: "category", data: monthlyTargets.map(({ month }) => month),
      axisLabel: { ...axisLabel, hideOverlap: true },
    },
    yAxis: { ...valueAxis, axisLabel: { ...axisLabel, formatter: "{value} %" } },
    tooltip: {
      trigger: "axis", confine: true,
      valueFormatter: (value) => typeof value === "number" ? percent(value) : "Sin comparación",
    },
    series: [
      {
        name: "Cumplimiento", type: "bar", barMaxWidth: 22, data: comparableTargets,
        itemStyle: { color: colors.green },
      },
      {
        name: "Meta", type: "line", data: comparableTargets.map((value) => value === null ? null : 100),
        lineStyle: { type: "dashed", color: colors.accent }, itemStyle: { color: colors.accent },
        symbolSize: 5,
      },
    ],
  };

  const hasNegativePayment = paymentMethods.some(({ amount }) => amount < 0);
  const hasMap = municipalities.some(({ latitude, longitude }) => hasCoordinates(latitude, longitude));

  return (
    <div className="report-stack">
      <div className="report-kpis overview-kpis">
        {cards.map(({ title, value, icon: Icon, query }) => (
          <section key={title} className="report-kpi">
            <div className="flex items-center justify-between gap-2">
              <h2>{title}</h2>
              <Icon size={16} aria-hidden="true" className="shrink-0" />
            </div>
            {query.isPending ? (
              <p className="overview-kpi-status" role="status">Consultando…</p>
            ) : query.isError ? (
              <p className="overview-kpi-status" role="alert">{describeQueryError(query.error)}</p>
            ) : (
              <p className="report-kpi-value">{value ?? "Sin meta comparable"}</p>
            )}
          </section>
        ))}
      </div>
      {summary.isError && (
        <div className="flex flex-wrap items-center gap-2">

          <button type="button" className="report-reset" disabled={summary.isFetching} onClick={() => summary.refetch()}>
            Reintentar
          </button>
        </div>
      )}
      {indicators?.invoiceCount === 0 && <p>No hay facturas aprobadas para los filtros seleccionados.</p>}

      <div className="overview-grid" ref={observePanels}>
        <OverviewPanel title="Evolución de ventas · COP" description={sameMonth ? "Ventas por día" : "Ventas por mes"}
          wide panel="temporal" enabled={temporalEnabled} href="/ventas" query={temporal} empty={!trend.length} emptyMessage="Sin ventas en el período.">
          <AnalyticsChart option={salesTrend} height={170} />
        </OverviewPanel>
        <OverviewPanel title="Ventas por ciudad · COP" description={citySelection ? "Cinco municipios · selecciona para filtrar" : "Cinco municipios por ventas"}
          panel="city" enabled={geographyEnabled} href="/tiendas" query={geography} empty={!cityRanking.length} emptyMessage="Sin ventas por municipio.">
          <AnalyticsChart height={170} option={ranking(
            cityRanking.map(({ city, department, municipalityCode }) => [city ?? municipalityCode, department].filter(Boolean).join(" · ")),
            cityRanking.map(({ sales }) => sales), "Ventas", colors.green, citySelection
          )} onSelect={citySelection ? (index) => {
            const city = cityRanking[index]?.city;
            if (city && selectableCities.has(city)) setFilters({ ...filters, city, storeId: "" });
          } : undefined} />
        </OverviewPanel>
        <OverviewPanel title="Ventas por tienda · COP" description={storeSelection ? "Cinco tiendas · selecciona para filtrar" : "Cinco tiendas por ventas"}
          panel="store" enabled={geographyEnabled} href="/tiendas" query={geography} empty={!storeRanking.length} emptyMessage="Sin ventas por tienda.">
          <AnalyticsChart height={170} option={ranking(
            storeRanking.map(({ storeName, storeId }) => `${storeName} (${storeId})`),
            storeRanking.map(({ sales }) => sales), "Ventas", colors.blue, storeSelection
          )} onSelect={storeSelection ? (index) => {
            const storeId = storeRanking[index]?.storeId;
            if (storeId && selectableStores.has(storeId)) setFilters({ ...filters, storeId });
          } : undefined} />
        </OverviewPanel>
        <OverviewPanel title="Productos más vendidos · COP" description="Cinco productos por importe de ventas"
          panel="products" enabled={productsEnabled} onDemand={() => setProductsRequested(true)}
          href="/productos" query={products} empty={!productRanking.length} emptyMessage="Sin ventas de productos.">
          <AnalyticsChart height={170} option={ranking(
            productRanking.map(({ productName, sku }) => `${productName} (${sku})`),
            productRanking.map(({ sales }) => sales), "Ventas", colors.blue
          )} />
        </OverviewPanel>
        <OverviewPanel title="Medios de pago · COP" description="Distribución del importe registrado"
          panel="payments" enabled={paymentsEnabled} href="/pagos" query={payments} empty={!paymentMethods.some(({ amount }) => amount !== 0)} emptyMessage="Sin importes de pago para distribuir.">
          <AnalyticsChart height={170} option={hasNegativePayment ? ranking(
            paymentMethods.map(({ name, code }) => `${name} (${code})`),
            paymentMethods.map(({ amount }) => amount), "Importe", colors.green
          ) : paymentDistribution} />
        </OverviewPanel>
        <OverviewPanel title="Frecuencia de compra" description="Clientes identificados por número de facturas"
          panel="customers" enabled={customersEnabled} href="/clientes" query={customers} empty={!frequency.some(({ customerCount }) => customerCount > 0)} emptyMessage="Sin compras con cliente identificado.">
          <AnalyticsChart option={customerFrequency} height={170} />
        </OverviewPanel>
        <OverviewPanel title="Cumplimiento mensual" description="Meses completos con metas comparables"
          href="/metas" query={targets} empty={!comparableTargets.some((value) => value !== null)} emptyMessage="Sin meses con metas comparables.">
          <AnalyticsChart option={targetTrend} height={170} />
        </OverviewPanel>
        <OverviewPanel title="Mapa de ventas por municipio" description="Ubicaciones disponibles en el catálogo geográfico"
          wide panel="map" enabled={geographyEnabled} href="/tiendas" query={geography} empty={!hasMap} emptyMessage="Sin municipios con coordenadas válidas para estos filtros.">
          <GeographicMap municipalities={municipalities} />
        </OverviewPanel>
      </div>
    </div>
  );
}
