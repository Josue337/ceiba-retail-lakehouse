"use client";

import { useState, type FormEvent, type ReactNode } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { DashboardApiError, describeQueryError, fetchDashboardData } from "@/lib/dashboard-api";

export const sessionQueryKey = ["session"] as const;

export default function DashboardSession({ children }: { children: ReactNode }) {
  const client = useQueryClient();
  const session = useQuery({
    queryKey: sessionQueryKey,
    queryFn: ({ signal }) => fetchDashboardData("/api/session", signal),
    staleTime: Infinity,
  });
  const [submitting, setSubmitting] = useState(false);
  const [failure, setFailure] = useState("");

  async function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting) return;
    const form = event.currentTarget;
    const code = new FormData(form).get("code");
    setSubmitting(true);
    setFailure("");
    try {
      const response = await fetch("/api/session", {
        method: "POST",
        headers: { "Content-Type": "text/plain" },
        body: typeof code === "string" ? code : "",
        cache: "no-store",
      });
      if (!response.ok) {
        setFailure(response.status === 401 ? "Código de acceso incorrecto." :
          response.status === 429 ? "Demasiados intentos. Vuelve a intentar en un minuto." :
          "No se pudo iniciar sesión. Comprueba la configuración del servidor.");
        return;
      }
      form.reset();
      client.removeQueries({ queryKey: ["dashboard"] });
      client.setQueryData(sessionQueryKey, { authenticated: true });
    } catch {
      setFailure("No se pudo conectar con el servidor.");
    } finally {
      setSubmitting(false);
    }
  }

  if (session.isSuccess) return children;

  const needsLogin = session.error instanceof DashboardApiError && session.error.status === 401;

  return (
    <main className="report-canvas">
      <section className="report-panel mx-auto mt-10 max-w-md p-5">
        <h1 className="mb-4 text-xl font-semibold">Acceso a Ceiba Retail Analytics</h1>
        {session.isFetching ? <p role="status">Verificando sesión…</p> : needsLogin ? (
          <form onSubmit={signIn} className="grid gap-3">
            <label>
              Código de acceso
              <input type="password" name="code" autoComplete="current-password" required
                maxLength={64} className="report-filter-input" />
            </label>
            <button className="report-reset" type="submit" disabled={submitting}>
              {submitting ? "Ingresando…" : "Ingresar"}
            </button>
            {failure && <p role="alert">{failure}</p>}
          </form>
        ) : (
          <>
            <p role="alert">{describeQueryError(session.error)}</p>
            <button className="report-reset mt-3" type="button" onClick={() => session.refetch()}>
              Reintentar
            </button>
          </>
        )}
      </section>
    </main>
  );
}
