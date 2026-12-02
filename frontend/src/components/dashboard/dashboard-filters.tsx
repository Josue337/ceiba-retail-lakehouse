"use client";

import type { SalesFilters } from "@/types/sales";
import type { ThemeColors } from "@/lib/themes";
import { defaultFilters } from "@/lib/dashboard-config";
import { useDashboardCatalog } from "@/hooks/use-dashboard-catalog";

interface DashboardFiltersProps {
  filters: SalesFilters;
  onChange: (filters: SalesFilters) => void;
  colors: ThemeColors;
}

export default function DashboardFilters({
  filters,
  onChange,
  colors,
}: DashboardFiltersProps) {
  const catalog = useDashboardCatalog();

  const cities = catalog.data?.cities ?? [];
  const stores = catalog.data?.stores ?? [];

  const catalogUnavailable =
    catalog.isPending || catalog.isError;

  const availableStores = stores.filter(
    (store) =>
      !filters.city || store.city === filters.city
  );

  const invalidDates =
    Boolean(filters.startDate && filters.endDate) &&
    filters.startDate > filters.endDate;

  const inputStyle = {
    backgroundColor: colors.background,
    borderColor: colors.border,
    color: colors.text,
  };

  const inputClass =
    "mt-2 w-full rounded-lg border px-3 py-2.5 text-sm outline-none focus:ring-1";

  return (
    <section
      className="mt-6 rounded-xl border p-5"
      style={{
        backgroundColor: colors.panel,
        borderColor: colors.border,
      }}
    >
      <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
        <h3
          className="text-lg font-semibold"
          style={{ color: colors.accent }}
        >
          Filtros comerciales
        </h3>

        <button
          type="button"
          onClick={() => onChange({ ...defaultFilters })}
          className="cursor-pointer rounded-lg border px-4 py-2 text-sm"
          style={{
            borderColor: colors.border,
            color: colors.accent,
          }}
        >
          ↻ Restablecer filtros
        </button>
      </div>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <label className="text-sm font-medium">
          Fecha inicial

          <input
            type="date"
            value={filters.startDate}
            onChange={(event) =>
              onChange({
                ...filters,
                startDate: event.target.value,
              })
            }
            className={inputClass}
            style={inputStyle}
            aria-invalid={invalidDates}
          />
        </label>

        <label className="text-sm font-medium">
          Fecha final

          <input
            type="date"
            value={filters.endDate}
            onChange={(event) =>
              onChange({
                ...filters,
                endDate: event.target.value,
              })
            }
            className={inputClass}
            style={inputStyle}
            aria-invalid={invalidDates}
          />
        </label>

        <label className="text-sm font-medium">
          Ciudad

          <select
            value={filters.city}
            disabled={catalogUnavailable}
            onChange={(event) =>
              onChange({
                ...filters,
                city: event.target.value,
                storeId: "",
              })
            }
            className={inputClass}
            style={inputStyle}
          >
            <option value="">Todas las ciudades</option>

            {cities.map((city) => (
              <option key={city} value={city}>
                {city}
              </option>
            ))}
          </select>
        </label>

        <label className="text-sm font-medium">
          Tienda

          <select
            value={filters.storeId}
            disabled={catalogUnavailable}
            onChange={(event) =>
              onChange({
                ...filters,
                storeId: event.target.value,
              })
            }
            className={inputClass}
            style={inputStyle}
          >
            <option value="">Todas las tiendas</option>

            {availableStores.map((store) => (
              <option key={store.id} value={store.id}>
                {store.name} ({store.id})
              </option>
            ))}
          </select>
        </label>
      </div>

      {catalog.isPending && (
        <p role="status" className="mt-4 text-sm opacity-70">
          Consultando catálogo del Data Warehouse...
        </p>
      )}

      {catalog.isError && (
        <div className="mt-4 flex flex-wrap items-center gap-3">
          <p role="alert" style={{ color: colors.red }}>
            No fue posible consultar las ciudades y tiendas.
          </p>

          <button
            type="button"
            onClick={() => catalog.refetch()}
            disabled={catalog.isFetching}
            className="rounded-lg border px-3 py-2 text-sm"
            style={{ borderColor: colors.border }}
          >
            Reintentar
          </button>
        </div>
      )}

      {catalog.isSuccess && (
        <p className="mt-4 text-xs opacity-70">
          Catálogo del Data Warehouse · {stores.length} tiendas
          · {cities.length} ciudades.
          Las fechas vacías consultan todo el período disponible.
        </p>
      )}

      {invalidDates && (
        <p
          role="alert"
          className="mt-4 text-sm"
          style={{ color: colors.red }}
        >
          La fecha inicial no puede ser posterior
          a la fecha final.
        </p>
      )}
    </section>
  );
}
