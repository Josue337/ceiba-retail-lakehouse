export interface Sale {
  id: string;
  date: string;
  city: string;
  storeId: string;
  storeName: string;
  customerId: string;
  amount: number;
}

export interface SalesFilters {
  startDate: string;
  endDate: string;
  city: string;
  storeId: string;
}

export interface SalesIndicators {
  totalSales: number;
  invoiceCount: number;
  averageTicket: number;
  customerCount: number;
}

export interface TemporalMetric {
  sales: number;
  invoiceCount: number;
}

export interface DailySales extends TemporalMetric {
  date: string;
}

export interface MonthlySales extends TemporalMetric {
  month: string;
}

export interface HourlySales extends TemporalMetric {
  hour: number;
}

export interface HeatmapSales extends TemporalMetric {
  weekday: number;
  hour: number;
}

export interface TemporalAnalytics {
  daily: DailySales[];
  monthly: MonthlySales[];
  hourly: HourlySales[];
  heatmap: HeatmapSales[];
}
