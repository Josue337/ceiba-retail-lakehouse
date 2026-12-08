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

type DashboardRequest = {
  consumers: number;
  run: () => void;
  result: Promise<unknown>;
};

const pending = new Map<string, DashboardRequest>();
const waiting: DashboardRequest[] = [];
let running = 0;

function startWaitingRequests() {
  while (running < 2 && waiting.length > 0) {
    waiting.shift()?.run();
  }
}

export async function fetchDashboardData(path: string, signal: AbortSignal, filters?: SalesFilters) {
  signal.throwIfAborted();
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filters ?? {})) {
    if (value) params.set(key, value);
  }
  params.sort();
  const query = params.toString();
  const url = `${path}${query ? "?" + query : ""}`;
  let request = pending.get(url);
  if (!request) {
    const { promise, resolve, reject } = Promise.withResolvers<unknown>();
    const entry: DashboardRequest = {
      consumers: 0,
      result: promise,
      run() {
        if (entry.consumers === 0) {
          pending.delete(url);
          reject(new DOMException("Consulta cancelada", "AbortError"));
          return;
        }
        running++;
        // Give a dispatched request time to finish before releasing its slot.
        void readDashboardResponse(url).finally(() => {
          pending.delete(url);
          running--;
          startWaitingRequests();
        }).then(resolve, reject);
      },
    };
    request = entry;
    pending.set(url, entry);
    if (path === "/api/sales/summary") waiting.unshift(entry);
    else waiting.push(entry);
  }
  request.consumers++;
  const release = () => { request.consumers--; };
  signal.addEventListener("abort", release, { once: true });
  startWaitingRequests();
  try {
    return await request.result;
  } finally {
    signal.removeEventListener("abort", release);
    if (!signal.aborted) release();
  }
}

async function readDashboardResponse(url: string) {
  let response: Response;
  try {
    response = await fetch(url, { cache: "no-store" });
  } catch {
    throw new DashboardApiError(503, "connectivity");
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new DashboardApiError(response.status, body?.error);
  }
  const data: unknown = await response.json();
  return data;
}
