"use client";

import { useState } from "react";
import {
  Menu,
  X,
  LayoutDashboard,
  ChartNoAxesCombined,
  Store,
  Users,
  Package,
  CreditCard,
  Database,
} from "lucide-react";

import type { ThemeColors } from "@/lib/themes";

const navigation = [
  { label: "Vista general", icon: LayoutDashboard },
  { label: "Ventas", icon: ChartNoAxesCombined },
  { label: "Tiendas", icon: Store },
  { label: "Clientes", icon: Users },
  { label: "Productos", icon: Package },
  { label: "Pagos", icon: CreditCard },
];

export default function MobileNavigation({
  colors,
}: {
  colors: ThemeColors;
}) {
  const [open, setOpen] = useState(false);

  return (
    <div className="md:hidden">
      <button
        type="button"
        onClick={() => setOpen((previous) => !previous)}
        className="rounded-lg border p-2"
        style={{
          color: colors.accent,
          borderColor: colors.border,
        }}
        aria-label={open ? "Cerrar menú" : "Abrir menú"}
        aria-expanded={open}
        aria-controls="mobile-navigation"
      >
        {open ? <X size={24} /> : <Menu size={24} />}
      </button>

      <nav
        id="mobile-navigation"
        hidden={!open}
        aria-label="Navegación móvil"
        className="absolute left-4 right-4 top-full z-50 mt-2 rounded-xl border p-4 shadow-xl"
        style={{
          backgroundColor: colors.panel,
          borderColor: colors.border,
        }}
      >
        <h2
          className="mb-1 text-lg font-bold"
          style={{ color: colors.accent }}
        >
          CEIBA RETAIL
        </h2>

        <p className="mb-5 text-xs">
          Lakehouse Analytics
        </p>

        <div className="space-y-2">
          {navigation.map((item, index) => {
            const Icon = item.icon;
            const active = index === 0;

            return (
              <button
                key={item.label}
                type="button"
                disabled={!active}
                onClick={() => setOpen(false)}
                aria-current={active ? "page" : undefined}
                className={`flex w-full items-center gap-3 rounded-lg p-3 text-sm ${
                  active ? "" : "opacity-50"
                }`}
                style={{
                  backgroundColor: active
                    ? colors.border
                    : "transparent",
                  color: active
                    ? colors.accent
                    : colors.text,
                }}
              >
                <Icon size={20} />
                {item.label}
              </button>
            );
          })}
        </div>

        <div
          className="mt-4 flex items-center gap-3 border-t pt-4"
          style={{ borderColor: colors.border }}
        >
          <Database
            size={20}
            style={{ color: colors.blue }}
          />

          <div>
            <p className="text-sm">Lakehouse</p>
            <p className="text-xs opacity-60">
              Integración pendiente
            </p>
          </div>
        </div>
      </nav>
    </div>
  );
}
