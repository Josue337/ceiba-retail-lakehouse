"use client";

import { useEffect, useMemo, useRef } from "react";
import { circleMarker, layerGroup, map, tileLayer, type Map } from "leaflet";

import "leaflet/dist/leaflet.css";

import { hasCoordinates } from "@/lib/geographic-analytics";
import type { MunicipalityAnalytics } from "@/types/sales";

const currency = new Intl.NumberFormat("es-CO", {
  style: "currency",
  currency: "COP",
  maximumFractionDigits: 0,
});

function createPopup(municipality: MunicipalityAnalytics) {
  const content = document.createElement("div");
  content.className = "space-y-2";

  const title = document.createElement("strong");
  title.textContent = municipality.city ?? municipality.municipalityCode;
  content.append(title);

  for (const line of [
    municipality.department,
    `DANE: ${municipality.municipalityCode}`,
    `Ventas: ${currency.format(municipality.sales)}`,
    `Facturas: ${municipality.invoiceCount}`,
    `Tiendas: ${municipality.storeCount}`,
  ]) {
    if (!line) continue;
    const row = document.createElement("div");
    row.textContent = line;
    content.append(row);
  }

  return content;
}

export default function GeographicMap({
  municipalities,
}: {
  municipalities: MunicipalityAnalytics[];
}) {
  const container = useRef<HTMLDivElement>(null);
  const instance = useRef<Map | null>(null);
  const located = useMemo(
    () => municipalities.filter(({ latitude, longitude }) => hasCoordinates(latitude, longitude)),
    [municipalities]
  );

  useEffect(() => {
    if (!container.current) return;

    // Next.js can restore a cached page and run its effects again on the same DOM.
    const currentMap = map(container.current, {
      center: [4.5, -74],
      zoom: 5,
      scrollWheelZoom: false,
    });
    tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    }).addTo(currentMap);
    instance.current = currentMap;

    return () => {
      instance.current = null;
      currentMap.remove();
    };
  }, []);

  useEffect(() => {
    const currentMap = instance.current;
    if (!currentMap) return;

    const maximum = Math.max(1, ...located.map(({ sales }) => Math.abs(sales)));
    const markers = layerGroup().addTo(currentMap);

    for (const municipality of located) {
      const { latitude, longitude, sales } = municipality;
      if (latitude === null || longitude === null) continue;

      circleMarker([latitude, longitude], {
        radius: Math.max(5, 35 * Math.sqrt(Math.abs(sales) / maximum)),
        color: "#92400e",
        fillColor: "#E6B450",
        fillOpacity: 0.75,
        weight: 2,
      })
        .bindPopup(() => createPopup(municipality))
        .addTo(markers);
    }

    return () => {
      markers.remove();
    };
  }, [located]);

  return (
    <div className="space-y-3">
      <div className="relative z-0 overflow-hidden rounded-md">
        <div ref={container} className="h-[280px] w-full" />
      </div>

      <p className="text-xs opacity-70">
        Municipios representados: {located.length} de{" "}
        {municipalities.length}.
        El tamaño de los círculos representa la magnitud
        de las ventas, con un radio mínimo de visibilidad.
      </p>

      {located.length < municipalities.length && (
        <p className="text-xs opacity-70">
          Algunos municipios no tienen coordenadas válidas
          o presentan inconsistencias geográficas.
          Sus ventas permanecen en los rankings.
        </p>
      )}
    </div>
  );
}
