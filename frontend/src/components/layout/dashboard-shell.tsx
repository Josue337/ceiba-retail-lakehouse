"use client";

import type { CSSProperties, ReactNode } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { ArrowLeft, BarChart3, Database, LogOut, Moon, Sun } from "lucide-react";

import DashboardRefresh from "./dashboard-refresh";
import DashboardFilters from "@/components/dashboard/dashboard-filters";
import { useDashboard } from "@/components/layout/dashboard-provider";
import { useTheme } from "@/hooks/use-theme";
import { navigation } from "@/lib/navigation";

export default function DashboardShell({ children }: { children: ReactNode }) {
  const { theme, colors, toggleTheme } = useTheme();
  const { filters, setFilters } = useDashboard();
  const pathname = usePathname();
  const active = navigation.find((item) => item.href === pathname) ?? navigation[0];
  const isLakehouse = active.href === "/lakehouse";
  const ThemeIcon = theme === "dark" ? Sun : Moon;

  return (
    <div
      className="report-shell"
      style={{
        "--report-canvas": colors.background,
        "--report-panel": colors.panel,
        "--report-border": colors.border,
        "--report-heading": colors.heading,
        "--report-accent": colors.accent,
        "--report-danger": colors.red,
        color: colors.text,
        colorScheme: theme,
      } as CSSProperties}
    >
      <header className="report-header">
        <div className="report-toolbar">
          <Link href="/" className="report-brand">
            <BarChart3 size={21} aria-hidden="true" />
            Ceiba Retail <span>Analytics</span>
          </Link>

          <div className="report-toolbar-actions">
            <Link
              href="/lakehouse"
              className="report-monitoring"
              aria-label="Monitorización técnica de Lakehouse"
              aria-current={isLakehouse ? "page" : undefined}
            >
              <Database size={16} aria-hidden="true" />
              Monitorización técnica
            </Link>

            <button
              type="button"
              onClick={toggleTheme}
              className="report-theme"
              aria-label={theme === "dark" ? "Activar modo claro" : "Activar modo oscuro"}
            >
              <ThemeIcon size={17} aria-hidden="true" />
            </button>
            <button type="button" className="report-theme" aria-label="Cerrar sesión"
              onClick={async () => {
                try {
                  const response = await fetch("/api/session", { method: "DELETE", cache: "no-store" });
                  if (response.ok) window.location.reload();
                  else window.alert("No se pudo cerrar la sesión.");
                } catch {
                  window.alert("No se pudo conectar para cerrar la sesión.");
                }
              }}>
              <LogOut size={17} aria-hidden="true" />
            </button>
          </div>
        </div>
      </header>

      <main className="report-canvas">
        {pathname !== "/" && (
          <Link href="/" className="report-back">
            <ArrowLeft size={15} aria-hidden="true" />
            Volver al tablero
          </Link>
        )}
        <div className="report-title">
          <div>
            <h1>{active.label}</h1>
            <p>{active.description}</p>
          </div>
          {!isLakehouse && <span>Moneda · COP</span>}
        </div>

        {!isLakehouse && (
          <DashboardFilters filters={filters} onChange={setFilters} colors={colors} />
        )}

        <DashboardRefresh />
        {children}
      </main>
    </div>
  );
}
