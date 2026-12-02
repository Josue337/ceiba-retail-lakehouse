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

export type TargetStatus =
  | "achieved"
  | "below_target"
  | "no_target"
  | "partial_period";

export interface TargetSummary {
  totalTarget: number;
  comparableSales: number;
  totalSales: number;
  salesWithoutTarget: number;
  achievement: number | null;
  gap: number | null;
  storeCount: number;
  achievedStoreCount: number;
  belowTargetStoreCount: number;
  noTargetStoreCount: number;
  partialStoreCount: number;
  comparableStoreMonths: number;
  missingTargetStoreMonths: number;
  partialStoreMonths: number;
}

export interface MonthlyTarget {
  month: string;
  target: number | null;
  comparableSales: number;
  totalSales: number;
  comparableStores: number;
  missingTargetStores: number;
  partialMonth: boolean;
  achievement: number | null;
}

export interface StoreTarget {
  storeId: string;
  storeName: string;
  city: string | null;
  target: number | null;
  comparableSales: number;
  totalSales: number;
  invoiceCount: number;
  comparableMonths: number;
  missingTargetMonths: number;
  partialMonths: number;
  achievement: number | null;
  gap: number | null;
  status: TargetStatus;
}

export interface TargetDetail {
  storeId: string;
  storeName: string;
  city: string | null;
  month: string;
  target: number | null;
  sales: number;
  invoiceCount: number;
  validTarget: boolean;
  partialMonth: boolean;
  comparable: boolean;
  achievement: number | null;
  gap: number | null;
  status: TargetStatus;
}

export interface TargetScope {
  startDate: string | null;
  endDate: string | null;
  completeMonthsOnly: boolean;
  hasPartialMonths: boolean;
  targetProration: boolean;
}

export interface TargetAnalytics {
  summary: TargetSummary;
  monthly: MonthlyTarget[];
  stores: StoreTarget[];
  details: TargetDetail[];
  scope: TargetScope;
}
