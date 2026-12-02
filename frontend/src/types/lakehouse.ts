export interface LakehouseSummary {
  dimensionCount: number;
  factCount: number;
  tableCount: number;
  totalRows: number;
  dimensionRows: number;
  factRows: number;
  matchingTables: number;
  mismatchedTables: number;
  unverifiedTables: number;
  publicationCount: number;
}

export interface WarehouseInventory {
  tableName: string;
  tableType: "dimension" | "fact";
  rowCount: number;
  publishedRows: number | null;
  difference: number | null;
  matchesPublication: boolean | null;
}

export interface PublicationReference {
  executionId: string;
  publishedAt: string;
}

export interface WarehousePublication
  extends PublicationReference {
  rowCounts: Record<string, number>;
}

export interface LakehouseStatus {
  checkedAt: string;
  summary: LakehouseSummary;
  inventory: WarehouseInventory[];
  latestPublication: PublicationReference | null;
  publications: WarehousePublication[];
  approvedSalesStates: string[];
}
