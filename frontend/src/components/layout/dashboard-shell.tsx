"use client";

import { useState, type ReactNode } from "react";
import { usePathname } from "next/navigation";
import { Sun, Moon } from "lucide-react";

import Sidebar from "@/components/layout/sidebar";
import MobileNavigation from "@/components/layout/mobile-navigation";
import DashboardFilters from "@/components/dashboard/dashboard-filters";

import { useDashboard } from "@/components/layout/dashboard-provider";
import { useTheme } from "@/hooks/use-theme";
import { navigation } from "@/lib/navigation";

export default function DashboardShell({
  children,
}: {
  children: ReactNode;
}) {
  const { theme, colors, toggleTheme } = useTheme();
  const { filters, setFilters } = useDashboard();
  const [collapsed, setCollapsed] = useState(false);

  const pathname = usePathname();

  const active =
    navigation.find((item) => item.href === pathname) ??
    navigation[0];

  return (
    <main
      className="flex min-h-screen transition-colors duration-300"
      style={{
        backgroundColor: colors.background,
        color: colors.text,
        colorScheme: theme,
      }}
    >
      <Sidebar
        colors={colors}
        collapsed={collapsed}
        onToggle={() => setCollapsed((value) => !value)}
      />

      <div className="min-w-0 flex-1">
        <header
          className="relative z-20 border-b px-4 py-5 sm:px-6"
          style={{
            backgroundColor: colors.panel,
            borderColor: colors.border,
          }}
        >
          <div className="mx-auto flex max-w-[1600px] flex-wrap items-center justify-between gap-4">
            <MobileNavigation colors={colors} />

            <div className="flex-1">
              <p className="text-xs opacity-60">
                Ceiba Retail / {active.label}
              </p>

              <h1
                className="mt-1 text-2xl font-bold"
                style={{ color: colors.accent }}
              >
                {active.label}
              </h1>

              <p className="mt-1 text-sm opacity-70">
                {active.description}
              </p>
            </div>

            <button
              type="button"
              onClick={toggleTheme}
              className="flex items-center gap-2 rounded-lg border px-4 py-2 text-sm"
              style={{
                borderColor: colors.border,
                color: colors.accent,
              }}
            >
              {theme === "dark" ? (
                <Sun size={18} />
              ) : (
                <Moon size={18} />
              )}

              {theme === "dark" ? "Modo claro" : "Modo oscuro"}
            </button>
          </div>
        </header>

        <section className="mx-auto max-w-[1600px] p-4 sm:p-6">
          {pathname !== "/lakehouse" && (
            <DashboardFilters
              filters={filters}
              onChange={setFilters}
              colors={colors}
            />
          )}

          <div className="mt-6">{children}</div>

          <footer
            className="mt-10 border-t py-6 text-center text-xs opacity-60"
            style={{ borderColor: colors.border }}
          >
            Ceiba Retail Analytics · Lakehouse AWS · 2026
          </footer>
        </section>
      </div>
    </main>
  );
}
