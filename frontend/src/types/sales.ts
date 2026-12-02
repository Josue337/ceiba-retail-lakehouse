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

export interface ProductSummary {
  sales: number;
  invoiceCount: number;
  productCount: number;
  units: number;
  unitsPerTicket: number;
  privateLabelSales: number;
  privateLabelShare: number | null;
}

export interface ProductGroupMetric {
  sales: number;
  productCount: number;
  invoiceCount: number;
}

export interface ProductCategory extends ProductGroupMetric {
  categoryCode: string | null;
  category: string;
}

export interface ProductBrand extends ProductGroupMetric {
  brandCode: string | null;
  brand: string;
}

export interface ProductPerformance {
  sku: string;
  productName: string;
  category: string | null;
  brand: string | null;
  isPrivateLabel: boolean | null;
  unitOfMeasure: string | null;
  quantity: number;
  sales: number;
  invoiceCount: number;
}

export interface ProductQuantity {
  unitOfMeasure: string | null;
  quantity: number;
}

export interface PrivateLabelMetric {
  segment: "private" | "other" | "unknown";
  sales: number;
  productCount: number;
}

export interface ProductAnalytics {
  summary: ProductSummary;
  categories: ProductCategory[];
  brands: ProductBrand[];
  products: ProductPerformance[];
  quantities: ProductQuantity[];
  privateLabels: PrivateLabelMetric[];
}

export interface MainPaymentMethod {
  code: string;
  name: string;
  amount: number;
}

export interface PaymentSummary {
  totalAmount: number;
  paymentCount: number;
  methodCount: number;
  invoiceCount: number;
  averagePayment: number;
  mixedInvoiceCount: number;
  mainMethod: MainPaymentMethod | null;
}

export interface PaymentMethod extends MainPaymentMethod {
  type: string;
  paymentCount: number;
  invoiceCount: number;
  averagePayment: number;
  share: number | null;
}

export interface MonthlyPayment extends MainPaymentMethod {
  month: string;
  paymentCount: number;
}

export interface PaymentReconciliation {
  invoiceCount: number;
  invoiceAmount: number;
  paymentAmount: number;
  difference: number;
  missingPaymentCount: number;
  mismatchedInvoiceCount: number;
}

export interface PaymentAnalytics {
  summary: PaymentSummary;
  methods: PaymentMethod[];
  monthly: MonthlyPayment[];
  reconciliation: PaymentReconciliation;
}
