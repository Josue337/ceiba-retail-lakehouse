"use client";

import {
  LayoutDashboard,
  ChartNoAxesCombined,
  Store,
  Users,
  Package,
  CreditCard,
  Database,
  PanelLeftClose,
  PanelLeftOpen,
} from "lucide-react";

import type { ThemeColors } from "@/lib/themes";

interface SidebarProps {
  colors: ThemeColors;
  collapsed: boolean;
  onToggle: () => void;
}

const navigation = [
  {
    label: "Vista general",
    icon: LayoutDashboard,
    available: true,
  },
  {
    label: "Ventas",
    icon: ChartNoAxesCombined,
    available: false,
  },
  {
    label: "Tiendas",
    icon: Store,
    available: false,
  },
  {
    label: "Clientes",
    icon: Users,
    available: false,
  },
  {
    label: "Productos",
    icon: Package,
    available: false,
  },
  {
    label: "Pagos",
    icon: CreditCard,
    available: false,
  },
];

export default function Sidebar({
  colors,
  collapsed,
  onToggle,
}: SidebarProps) {
  return (
    <aside
      className={`sticky top-0 hidden h-screen shrink-0 flex-col border-r transition-all duration-300 md:flex ${
        collapsed ? "w-20" : "w-64"
      }`}
      style={{
        backgroundColor: colors.panel,
        borderColor: colors.border,
        color: colors.text,
      }}
    >
      <div
        className="flex h-20 items-center justify-between border-b px-5"
        style={{ borderColor: colors.border }}
      >
        {!collapsed && (
          <div>
            <h2
              className="text-lg font-bold tracking-wider"
              style={{ color: colors.accent }}
            >
              CEIBA RETAIL
            </h2>

            <p className="mt-1 text-xs">
              Lakehouse Analytics
            </p>
          </div>
        )}

        <button
          type="button"
          onClick={onToggle}
          className="cursor-pointer rounded-lg p-2"
          style={{ color: colors.accent }}
          aria-label={
            collapsed ? "Expandir menú" : "Contraer menú"
          }
          aria-expanded={!collapsed}
          title={
            collapsed ? "Expandir menú" : "Contraer menú"
          }
        >
          {collapsed ? (
            <PanelLeftOpen size={22} />
          ) : (
            <PanelLeftClose size={22} />
          )}
        </button>
      </div>

      <nav
        className="flex-1 overflow-y-auto px-3 py-6"
        aria-label="Navegación principal"
      >
        {!collapsed && (
          <p className="mb-4 px-3 text-xs font-semibold tracking-widest opacity-60">
            ANÁLISIS COMERCIAL
          </p>
        )}

        <div className="space-y-2">
          {navigation.map((item) => {
            const Icon = item.icon;

            return (
              <button
                key={item.label}
                type="button"
                disabled={!item.available}
                aria-current={
                  item.available ? "page" : undefined
                }
                aria-label={item.label}
                title={
                  item.available
                    ? item.label
                    : `${item.label} - Próximamente`
                }
                className={`flex w-full items-center gap-3 rounded-lg px-3 py-3 text-left text-sm ${
                  collapsed ? "justify-center" : ""
                } ${
                  item.available
                    ? "cursor-default font-medium"
                    : "cursor-not-allowed opacity-50"
                }`}
                style={{
                  backgroundColor: item.available
                    ? colors.border
                    : "transparent",
                  color: item.available
                    ? colors.accent
                    : colors.text,
                }}
              >
                <Icon size={20} className="shrink-0" />

                {!collapsed && (
                  <span>{item.label}</span>
                )}
              </button>
            );
          })}
        </div>

        <div
          className="my-6 border-t"
          style={{ borderColor: colors.border }}
        />

        {!collapsed && (
          <p className="mb-4 px-3 text-xs font-semibold tracking-widest opacity-60">
            PROYECTO
          </p>
        )}

        <div
          className={`flex items-center gap-3 rounded-lg px-3 py-3 ${
            collapsed ? "justify-center" : ""
          }`}
          title="Lakehouse - Integración pendiente"
        >
          <Database
            size={20}
            style={{ color: colors.blue }}
            className="shrink-0"
          />

          {!collapsed && (
            <div>
              <p className="text-sm">Lakehouse</p>
              <p className="mt-1 text-xs opacity-60">
                Integración pendiente
              </p>
            </div>
          )}
        </div>
      </nav>

      {!collapsed && (
        <div
          className="border-t p-5"
          style={{ borderColor: colors.border }}
        >
          <div className="flex items-center gap-2">
            <span
              className="h-2 w-2 rounded-full"
              style={{ backgroundColor: colors.green }}
            />
            <p className="text-xs">Modo prototipo</p>
          </div>

          <p className="mt-2 text-xs opacity-60">
            Versión 0.1.0
          </p>

          <p className="mt-1 text-xs opacity-60">
            Proyecto académico 2026
          </p>
        </div>
      )}
    </aside>
  );
}
