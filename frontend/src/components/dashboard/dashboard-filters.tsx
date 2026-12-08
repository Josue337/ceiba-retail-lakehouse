"use client";

import { RotateCcw, SlidersHorizontal } from "lucide-react";
import type { SalesFilters } from "@/types/sales";
import type { ThemeColors } from "@/lib/themes";
import { describeQueryError } from "@/lib/dashboard-api";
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

  return (
    <section className="report-slicers" aria-labelledby="report-filters">
      <div className="report-slicer-grid">
        <h2 id="report-filters" className="report-slicer-title">
          <SlidersHorizontal size={16} aria-hidden="true" />
          Filtros
        </h2>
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
            className="report-filter-input"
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
            className="report-filter-input"
            aria-invalid={invalidDates}
          />
        </label>

        <label className="text-sm font-medium">
          <span id="report-filter-city">Ciudad</span>

          <select
            aria-labelledby="report-filter-city"
            value={filters.city}
            disabled={catalogUnavailable}
            onChange={(event) =>
              onChange({
                ...filters,
                city: event.target.value,
                storeId: "",
              })
            }
            className="report-filter-input"
          >
            <option value="">Todas las ciudades</option>

            {filters.city && !cities.includes(filters.city) && (
              <option value={filters.city}>{filters.city} (seleccionada)</option>
            )}
            {cities.map((city) => (
              <option key={city} value={city}>
                {city}
              </option>
            ))}
          </select>
        </label>

        <label className="text-sm font-medium">
          <span id="report-filter-store">Tienda</span>

          <select
            aria-labelledby="report-filter-store"
            value={filters.storeId}
            disabled={catalogUnavailable}
            onChange={(event) =>
              onChange({
                ...filters,
                storeId: event.target.value,
              })
            }
            className="report-filter-input"
          >
            <option value="">Todas las tiendas</option>

            {filters.storeId && !availableStores.some(({ id }) => id === filters.storeId) && (
              <option value={filters.storeId}>{filters.storeId} (seleccionada)</option>
            )}
            {availableStores.map((store) => (
              <option key={store.id} value={store.id}>
                {store.name} ({store.id})
              </option>
            ))}
          </select>
        </label>
        <button
          type="button"
          onClick={() => onChange({ ...defaultFilters })}
          className="report-reset"
        >
          <RotateCcw size={14} aria-hidden="true" />
          Restablecer filtros
        </button>
      </div>

      {!filters.startDate && !filters.endDate && (
        <p className="mt-2 text-sm opacity-70">Período: todo el historial disponible.</p>
      )}

      {catalog.isPending && (
        <p role="status" className="mt-2 text-sm opacity-70">
          Consultando catálogo del Data Warehouse...
        </p>
      )}

      {catalog.isError && (
        <div className="mt-2 flex flex-wrap items-center gap-3">
          <p role="alert" style={{ color: colors.red }}>
            {describeQueryError(catalog.error)}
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

      <p className="report-slicer-caption">
        Fechas vacías incluyen todo el período disponible.
        {catalog.isSuccess && ` Catálogo: ${stores.length} tiendas · ${cities.length} ciudades.`}
      </p>

      {invalidDates && (
        <p
          role="alert"
          className="mt-2 text-sm"
          style={{ color: colors.red }}
        >
          La fecha inicial no puede ser posterior
          a la fecha final.
        </p>
      )}
    </section>
  );
}
