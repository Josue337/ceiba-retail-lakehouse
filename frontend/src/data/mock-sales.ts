import type { Sale } from "@/types/sales";

export const stores = [
  { id: "T001", name: "Bogotá Centro", city: "Bogotá" },
  { id: "T002", name: "Bogotá Norte", city: "Bogotá" },
  { id: "T003", name: "Medellín Centro", city: "Medellín" },
  { id: "T004", name: "Medellín Sur", city: "Medellín" },
  { id: "T005", name: "Cali Centro", city: "Cali" },
  { id: "T006", name: "Cali Norte", city: "Cali" },
  { id: "T007", name: "Cúcuta Centro", city: "Cúcuta" },
  { id: "T008", name: "Cúcuta Norte", city: "Cúcuta" },
  { id: "T009", name: "Bucaramanga Centro", city: "Bucaramanga" },
  { id: "T010", name: "Bucaramanga Norte", city: "Bucaramanga" },
];

export const cities = [
  ...new Set(stores.map((store) => store.city)),
].sort();

export const defaultFilters = {
  startDate: "2026-09-01",
  endDate: "2026-09-30",
  city: "",
  storeId: "",
};

function generateSales(): Sale[] {
  const sales: Sale[] = [];

  for (let month = 1; month <= 9; month++) {
    const daysInMonth = new Date(
      Date.UTC(2026, month, 0)
    ).getUTCDate();

    for (let i = 0; i < 3482; i++) {
      const index = (month - 1) * 3482 + i;
      const store = stores[index % stores.length];

      const day = (Math.floor(index / 10) % daysInMonth) + 1;

      const date = [
        "2026",
        String(month).padStart(2, "0"),
        String(day).padStart(2, "0"),
      ].join("-");

      const amount =
        12000 +
        ((index * 7919) % 40000) +
        month * 500;

      sales.push({
        id: `FAC-${String(index + 1).padStart(6, "0")}`,
        date,
        city: store.city,
        storeId: store.id,
        storeName: store.name,
        customerId: `CLI-${String(
          (index * 37) % 5000 + 1
        ).padStart(5, "0")}`,
        amount,
      });
    }
  }

  return sales;
}

export const mockSales = generateSales();
