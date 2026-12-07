"use client";

import { useRef, useState } from "react";
import { useIsFetching, useQueryClient } from "@tanstack/react-query";
import { RefreshCw } from "lucide-react";

import { refreshDashboard } from "@/lib/dashboard-refresh";
import { useDashboard } from "./dashboard-provider";

const clock = new Intl.DateTimeFormat("es-CO", {
  dateStyle: "short",
  timeStyle: "medium",
  timeZone: "America/Bogota",
});

export default function DashboardRefresh() {
  const { filters } = useDashboard();
  const client = useQueryClient();
  const backgroundFetching = useIsFetching({
    queryKey: ["dashboard"],
    predicate: (query) => query.state.data !== undefined,
  });
  const running = useRef(false);
  const [updating, setUpdating] = useState(false);
  const [lastSuccess, setLastSuccess] = useState<number>();
  const [failures, setFailures] = useState(0);
  const [publicationChanged, setPublicationChanged] = useState(false);
  const invalidDates = Boolean(filters.startDate && filters.endDate && filters.startDate > filters.endDate);

  async function update() {
    if (running.current || invalidDates) return;
    running.current = true;
    setUpdating(true);
    setFailures(0);
    try {
      const result = await refreshDashboard(client, filters);
      setFailures(result.failures);
      setPublicationChanged(result.publicationChanged);
      if (result.failures === 0) setLastSuccess(Date.now());
    } finally {
      running.current = false;
      setUpdating(false);
    }
  }

  return (
    <div className="report-refresh">
      <button className="report-reset" type="button" onClick={update} disabled={updating || invalidDates}>
        <RefreshCw size={14} aria-hidden="true" />
        {updating ? "Actualizando datos…" : "Actualizar datos"}
      </button>
      <div aria-live="polite">
        {!updating && backgroundFetching > 0 && <p>Actualizando consultas…</p>}
        {!updating && failures > 0 && <p>{failures} de 9 consultas fallaron. Puedes volver a actualizar.</p>}
        {lastSuccess && <p>Última actualización completa: {clock.format(lastSuccess)} (Bogotá)</p>}
        {!updating && publicationChanged && <p>Monitorización detectó un cambio de publicación Gold.</p>}
        {(lastSuccess || failures > 0) && <p>Cada informe se consulta por separado.</p>}
      </div>
    </div>
  );
}
