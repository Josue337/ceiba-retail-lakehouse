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

export interface StoreAnalytics {
  storeId: string;
  storeName: string;
  municipalityCode: string;
  city: string | null;
  department: string | null;
  region: string | null;
  storeFormat: string;
  latitude: number | null;
  longitude: number | null;
  areaM2: number | null;
  sales: number;
  invoiceCount: number;
  averageTicket: number;
  salesPerM2: number | null;
}

export interface GeographicAnalytics {
  stores: StoreAnalytics[];
}

export interface MunicipalityAnalytics {
  municipalityCode: string;
  city: string | null;
  department: string | null;
  latitude: number | null;
  longitude: number | null;
  sales: number;
  invoiceCount: number;
  storeCount: number;
}
