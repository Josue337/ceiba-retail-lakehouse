import type {
  StoreAnalytics,
  MunicipalityAnalytics,
} from "@/types/sales";

export function hasCoordinates(
  latitude: number | null,
  longitude: number | null
): boolean {
  return (
    latitude !== null &&
    longitude !== null &&
    Number.isFinite(latitude) &&
    Number.isFinite(longitude) &&
    latitude >= -90 &&
    latitude <= 90 &&
    longitude >= -180 &&
    longitude <= 180
  );
}

export function aggregateMunicipalities(
  stores: StoreAnalytics[]
): MunicipalityAnalytics[] {
  const groups = new Map<string, MunicipalityAnalytics>();
  const conflicts = new Set<string>();

  for (const store of stores) {
    const code = store.municipalityCode;
    const valid = hasCoordinates(
      store.latitude,
      store.longitude
    );

    let municipality = groups.get(code);

    if (!municipality) {
      municipality = {
        municipalityCode: code,
        city: store.city,
        department: store.department,
        latitude: null,
        longitude: null,
        sales: 0,
        invoiceCount: 0,
        storeCount: 0,
      };

      groups.set(code, municipality);
    }

    municipality.sales += store.sales;
    municipality.invoiceCount += store.invoiceCount;
    municipality.storeCount += 1;

    if (valid && !conflicts.has(code)) {
      if (municipality.latitude === null) {
        municipality.latitude = store.latitude;
        municipality.longitude = store.longitude;
      } else if (
        municipality.latitude !== store.latitude ||
        municipality.longitude !== store.longitude
      ) {
        conflicts.add(code);
        municipality.latitude = null;
        municipality.longitude = null;
      }
    }
  }

  return Array.from(groups.values()).sort(
    (a, b) =>
      b.sales - a.sales ||
      a.municipalityCode.localeCompare(b.municipalityCode)
  );
}
