export interface CatalogStore {
  id: string;
  name: string;
  city: string | null;
}

export interface DashboardCatalog {
  cities: string[];
  stores: CatalogStore[];
}
