"use client";

import {
  MapContainer,
  TileLayer,
  CircleMarker,
  Popup,
} from "react-leaflet";

import "leaflet/dist/leaflet.css";

import { hasCoordinates } from "@/lib/geographic-analytics";
import type { MunicipalityAnalytics } from "@/types/sales";

const currency = new Intl.NumberFormat("es-CO", {
  style: "currency",
  currency: "COP",
  maximumFractionDigits: 0,
});

export default function GeographicMap({
  municipalities,
}: {
  municipalities: MunicipalityAnalytics[];
}) {
  const located = municipalities.filter(
    (item) => hasCoordinates(
      item.latitude,
      item.longitude
    )
  );

  const maximum = Math.max(
    1,
    ...located.map((item) => Math.abs(item.sales))
  );

  return (
    <div className="space-y-3">
      <div className="relative z-0 overflow-hidden rounded-xl">
        <MapContainer
          center={[4.5, -74]}
          zoom={5}
          scrollWheelZoom={false}
          style={{
            height: 480,
            width: "100%",
          }}
        >
          <TileLayer
            attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
            url="https://tile.openstreetmap.org/{z}/{x}/{y}.png"
          />

          {located.map((item) => (
            <CircleMarker
              key={item.municipalityCode}
              center={[
                item.latitude!,
                item.longitude!,
              ]}
              radius={Math.max(
                5,
                35 * Math.sqrt(
                  Math.abs(item.sales) / maximum
                )
              )}
              pathOptions={{
                color: "#92400e",
                fillColor: "#E6B450",
                fillOpacity: 0.75,
                weight: 2,
              }}
            >
              <Popup>
                <div className="space-y-2">
                  <strong>
                    {item.city ?? item.municipalityCode}
                  </strong>

                  <div>{item.department}</div>
                  <div>DANE: {item.municipalityCode}</div>
                  <div>Ventas: {currency.format(item.sales)}</div>
                  <div>Facturas: {item.invoiceCount}</div>
                  <div>Tiendas: {item.storeCount}</div>
                </div>
              </Popup>
            </CircleMarker>
          ))}
        </MapContainer>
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
