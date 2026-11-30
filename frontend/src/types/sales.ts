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
