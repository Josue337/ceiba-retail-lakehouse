import type { QueryClient } from "@tanstack/react-query";
import { customerAnalyticsOptions } from "@/hooks/use-customer-analytics";
import { dashboardCatalogOptions } from "@/hooks/use-dashboard-catalog";
import { geographicAnalyticsOptions } from "@/hooks/use-geographic-analytics";
import { lakehouseStatusOptions } from "@/hooks/use-lakehouse-status";
import { paymentAnalyticsOptions } from "@/hooks/use-payment-analytics";
import { productAnalyticsOptions } from "@/hooks/use-product-analytics";
import { salesSummaryOptions } from "@/hooks/use-sales-summary";
import { targetAnalyticsOptions } from "@/hooks/use-target-analytics";
import { temporalAnalyticsOptions } from "@/hooks/use-temporal-analytics";
import type { SalesFilters } from "@/types/sales";

export async function refreshDashboard(client: QueryClient, filters: SalesFilters) {
  const monitor = lakehouseStatusOptions();
  const previous = client.getQueryData(monitor.queryKey)?.latestPublication?.executionId;
  await client.invalidateQueries({ queryKey: ["dashboard"], refetchType: "none" });
  // fetchQuery shares any running requests and also refreshes reports off screen.
  const results = await Promise.allSettled([
    client.fetchQuery(salesSummaryOptions(filters)),
    client.fetchQuery(temporalAnalyticsOptions(filters)),
    client.fetchQuery(geographicAnalyticsOptions(filters)),
    client.fetchQuery(customerAnalyticsOptions(filters)),
    client.fetchQuery(productAnalyticsOptions(filters)),
    client.fetchQuery(paymentAnalyticsOptions(filters)),
    client.fetchQuery(targetAnalyticsOptions(filters)),
    client.fetchQuery(dashboardCatalogOptions()),
    client.fetchQuery(monitor),
  ]);
  const latest = results[8].status === "fulfilled" ? results[8].value.latestPublication?.executionId : undefined;
  return {
    failures: results.filter((result) => result.status === "rejected").length,
    publicationChanged: Boolean(previous && latest && previous !== latest),
  };
}
