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

export interface CustomerMetric {
  customerCount: number;
  invoiceCount: number;
  sales: number;
}

export interface CustomerSummary extends CustomerMetric {
  recurrentCount: number;
  recurrenceRate: number;
  averageFrequency: number;
  averageTicket: number;
  averageSpend: number;
}

export type CustomerSegment = "1" | "2-3" | "4-6" | "7+";

export interface CustomerFrequency extends CustomerMetric {
  segment: CustomerSegment;
}

export interface MonthlyCustomers extends CustomerMetric {
  month: string;
}

export interface CityCustomers extends CustomerMetric {
  city: string;
}

export interface CustomerAnalytics {
  summary: CustomerSummary;
  frequency: CustomerFrequency[];
  monthly: MonthlyCustomers[];
  cities: CityCustomers[];
}
