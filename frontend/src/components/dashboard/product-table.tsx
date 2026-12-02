"use client";

import { useState } from "react";
import { Search, ChevronLeft, ChevronRight } from "lucide-react";

import { useTheme } from "@/hooks/use-theme";
import type { ProductPerformance } from "@/types/sales";

const currency = new Intl.NumberFormat("es-CO", {
  style: "currency",
  currency: "COP",
  maximumFractionDigits: 2,
});

const number = new Intl.NumberFormat("es-CO", {
  maximumFractionDigits: 3,
});

const PAGE_SIZE = 10;

type SortMode = "sales" | "name" | "invoices";

export default function ProductTable({
  products,
}: {
  products: ProductPerformance[];
}) {
  const { colors } = useTheme();

  const [search, setSearch] = useState("");
  const [sort, setSort] = useState<SortMode>("sales");
  const [page, setPage] = useState(1);

  const term = search.trim().toLocaleLowerCase("es-CO");

  const filtered = products
    .filter((product) =>
      [
        product.sku,
        product.productName,
        product.category,
        product.brand,
      ].some((value) =>
        (value ?? "")
          .toLocaleLowerCase("es-CO")
          .includes(term)
      )
    )
    .sort((a, b) => {
      if (sort === "name") {
        return a.productName.localeCompare(
          b.productName,
          "es"
        );
      }

      if (sort === "invoices") {
        return b.invoiceCount - a.invoiceCount ||
          a.sku.localeCompare(b.sku);
      }

      return b.sales - a.sales ||
        a.sku.localeCompare(b.sku);
    });

  const totalPages = Math.max(
    1,
    Math.ceil(filtered.length / PAGE_SIZE)
  );

  const currentPage = Math.min(page, totalPages);

  const visible = filtered.slice(
    (currentPage - 1) * PAGE_SIZE,
    currentPage * PAGE_SIZE
  );

  return (
    <div className="space-y-4">
      <div className="flex flex-col gap-3 sm:flex-row">
        <div
          className="flex flex-1 items-center gap-3 rounded-lg border px-3"
          style={{ borderColor: colors.border }}
        >
          <Search size={18} />

          <input
            type="search"
            aria-label="Buscar productos"
            placeholder="Buscar SKU, producto, categoría o marca..."
            value={search}
            onChange={(event) => {
              setSearch(event.target.value);
              setPage(1);
            }}
            className="w-full bg-transparent py-3 text-sm outline-none"
          />
        </div>

        <select
          aria-label="Ordenar productos"
          value={sort}
          onChange={(event) => {
            setSort(event.target.value as SortMode);
            setPage(1);
          }}
          className="rounded-lg border px-3 py-3 text-sm"
          style={{
            backgroundColor: colors.panel,
            borderColor: colors.border,
            color: colors.text,
          }}
        >
          <option value="sales">Mayor importe</option>
          <option value="invoices">Más facturas</option>
          <option value="name">Nombre A-Z</option>
        </select>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full min-w-[1050px] text-left text-sm">
          <thead>
            <tr
              className="border-b"
              style={{ borderColor: colors.border }}
            >
              {[
                "SKU",
                "Producto",
                "Categoría",
                "Marca",
                "Marca propia",
                "Cantidad",
                "Facturas",
                "Importe",
              ].map((label) => (
                <th
                  key={label}
                  scope="col"
                  className="whitespace-nowrap px-3 py-4"
                  style={{ color: colors.heading }}
                >
                  {label}
                </th>
              ))}
            </tr>
          </thead>

          <tbody>
            {visible.map((product) => (
              <tr
                key={product.sku}
                className="border-b"
                style={{ borderColor: colors.border }}
              >
                <td className="px-3 py-4 font-mono">
                  {product.sku}
                </td>

                <td className="px-3 py-4 font-semibold">
                  {product.productName}
                </td>

                <td className="px-3 py-4">
                  {product.category ?? "N/D"}
                </td>

                <td className="px-3 py-4">
                  {product.brand ?? "N/D"}
                </td>

                <td className="px-3 py-4">
                  {product.isPrivateLabel === null
                    ? "N/D"
                    : product.isPrivateLabel
                      ? "Sí"
                      : "No"}
                </td>

                <td className="whitespace-nowrap px-3 py-4">
                  {number.format(product.quantity)}{" "}
                  {product.unitOfMeasure ?? "N/D"}
                </td>

                <td className="px-3 py-4">
                  {number.format(product.invoiceCount)}
                </td>

                <td
                  className="whitespace-nowrap px-3 py-4 font-semibold"
                  style={{ color: colors.accent }}
                >
                  {currency.format(product.sales)}
                </td>
              </tr>
            ))}

            {visible.length === 0 && (
              <tr>
                <td
                  colSpan={8}
                  className="py-10 text-center opacity-70"
                >
                  No se encontraron productos.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3 text-sm">
        <p className="opacity-70">
          {number.format(filtered.length)} productos
          encontrados
        </p>

        <div className="flex items-center gap-3">
          <button
            type="button"
            aria-label="Página anterior"
            disabled={currentPage <= 1}
            onClick={() => setPage(currentPage - 1)}
            className="rounded-lg border p-2 disabled:opacity-30"
            style={{ borderColor: colors.border }}
          >
            <ChevronLeft size={18} />
          </button>

          <span>
            {currentPage} / {totalPages}
          </span>

          <button
            type="button"
            aria-label="Página siguiente"
            disabled={currentPage >= totalPages}
            onClick={() => setPage(currentPage + 1)}
            className="rounded-lg border p-2 disabled:opacity-30"
            style={{ borderColor: colors.border }}
          >
            <ChevronRight size={18} />
          </button>
        </div>
      </div>
    </div>
  );
}
