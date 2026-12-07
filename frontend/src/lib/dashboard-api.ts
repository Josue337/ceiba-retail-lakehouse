import type { SalesFilters } from "@/types/sales";

export class DashboardApiError extends Error {
  constructor(readonly status: number, readonly code?: string) {
    super("Error de consulta del dashboard");
  }
}

export function describeQueryError(error: unknown) {
  if (!(error instanceof DashboardApiError)) return "La respuesta del servicio no coincide con el contrato.";
  if (error.status === 401) return "Inicia sesión para consultar los datos.";
  if (error.status === 403) return "La API rechazó la autorización del servidor.";
  if (error.status === 404) return "Este endpoint todavía no está disponible.";
  if (error.status === 400) return "La API rechazó los filtros. Revisa los valores seleccionados.";
  if (error.status === 429) return "Se alcanzó el límite de consultas. Intenta de nuevo en un momento.";
  if (error.code === "timeout") return "La consulta agotó el tiempo de espera.";
  if (error.code === "connectivity") return "No se pudo conectar con el servicio de datos.";
  if (error.code === "configuration") return "La configuración de acceso del servidor está incompleta.";
  return "El servicio de datos está temporalmente indisponible.";
}

export async function fetchDashboardData(path: string, signal: AbortSignal, filters?: SalesFilters) {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filters ?? {})) {
    if (value) params.set(key, value);
  }
  const query = params.toString();
  let response: Response;
  try {
    response = await fetch(`${path}${query ? "?" + query : ""}`, { signal, cache: "no-store" });
  } catch (error) {
    if (signal.aborted) throw error;
    throw new DashboardApiError(503, "connectivity");
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new DashboardApiError(response.status, body?.error);
  }
  const data: unknown = await response.json();
  return data;
}
