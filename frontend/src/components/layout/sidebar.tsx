"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import {
  PanelLeftClose,
  PanelLeftOpen,
} from "lucide-react";

import { navigation } from "@/lib/navigation";
import type { ThemeColors } from "@/lib/themes";

interface SidebarProps {
  colors: ThemeColors;
  collapsed: boolean;
  onToggle: () => void;
}

export default function Sidebar({
  colors,
  collapsed,
  onToggle,
}: SidebarProps) {
  const pathname = usePathname();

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
            const active = pathname === item.href;

            return (
              <Link
                key={item.href}
                href={item.href}
                aria-current={active ? "page" : undefined}
                aria-label={item.label}
                title={item.label}
                className={`flex w-full items-center gap-3 rounded-lg px-3 py-3 text-sm transition-colors hover:opacity-80 ${
                  collapsed ? "justify-center" : ""
                } ${active ? "font-semibold" : ""}`}
                style={{
                  backgroundColor: active
                    ? colors.border
                    : "transparent",
                  color: active
                    ? colors.accent
                    : colors.text,
                }}
              >
                <Icon size={20} className="shrink-0" />
                {!collapsed && <span>{item.label}</span>}
              </Link>
            );
          })}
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
            <p className="text-xs">Entorno de desarrollo</p>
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
