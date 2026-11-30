import type {
  Sale,
  SalesFilters,
  SalesIndicators,
} from "@/types/sales";

export function filterSales(
  sales: Sale[],
  filters: SalesFilters
): Sale[] {
  return sales.filter((sale) => {
    const matchesStart =
      !filters.startDate ||
      sale.date >= filters.startDate;

    const matchesEnd =
      !filters.endDate ||
      sale.date <= filters.endDate;

    const matchesCity =
      !filters.city ||
      sale.city === filters.city;

    const matchesStore =
      !filters.storeId ||
      sale.storeId === filters.storeId;

    return (
      matchesStart &&
      matchesEnd &&
      matchesCity &&
      matchesStore
    );
  });
}

export function calculateIndicators(
  sales: Sale[]
): SalesIndicators {
  const totalSales = sales.reduce(
    (total, sale) => total + sale.amount,
    0
  );

  const invoiceCount = sales.length;

  const customerCount = new Set(
    sales.map((sale) => sale.customerId)
  ).size;

  return {
    totalSales,
    invoiceCount,
    averageTicket:
      invoiceCount > 0
        ? totalSales / invoiceCount
        : 0,
    customerCount,
  };
}

export function calculateMonthlySales(sales: Sale[]) {
  const totals = new Map<string, number>();

  for (const sale of sales) {
    const month = sale.date.slice(0, 7);

    totals.set(
      month,
      (totals.get(month) ?? 0) + sale.amount
    );
  }

  return Array.from(totals.entries())
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([month, sales]) => ({
      month,
      sales,
    }));
}

export function calculateCitySales(sales: Sale[]) {
  const totals = new Map<string, number>();

  for (const sale of sales) {
    totals.set(
      sale.city,
      (totals.get(sale.city) ?? 0) + sale.amount
    );
  }

  return Array.from(totals.entries())
    .map(([city, sales]) => ({
      city,
      sales,
    }))
    .sort((a, b) => b.sales - a.sales);
}

export function calculateDailySales(sales: Sale[]) {
  const totals = new Map<string, number>();

  for (const sale of sales) {
    const date = sale.date;

    totals.set(
      date,
      (totals.get(date) ?? 0) + sale.amount
    );
  }

  return Array.from(totals.entries())
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([period, sales]) => ({
      period,
      sales,
    }));
}

export function calculateSalesTrend(
  sales: Sale[],
  filters: SalesFilters
) {
  const daily =
    Boolean(filters.startDate && filters.endDate) &&
    filters.startDate.slice(0, 7) ===
      filters.endDate.slice(0, 7);

  return {
    granularity: daily
      ? ("daily" as const)
      : ("monthly" as const),

    data: daily
      ? calculateDailySales(sales)
      : calculateMonthlySales(sales).map(
          ({ month, sales }) => ({
            period: month,
            sales,
          })
        ),
  };
}
