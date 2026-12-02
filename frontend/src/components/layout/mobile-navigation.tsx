"use client";

import { useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Menu, X } from "lucide-react";

import { navigation } from "@/lib/navigation";
import type { ThemeColors } from "@/lib/themes";

export default function MobileNavigation({
  colors,
}: {
  colors: ThemeColors;
}) {
  const [open, setOpen] = useState(false);
  const pathname = usePathname();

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
          className="mb-5 text-lg font-bold"
          style={{ color: colors.accent }}
        >
          CEIBA RETAIL
        </h2>

        <div className="space-y-2">
          {navigation.map((item) => {
            const Icon = item.icon;
            const active = pathname === item.href;

            return (
              <Link
                key={item.href}
                href={item.href}
                onClick={() => setOpen(false)}
                aria-current={active ? "page" : undefined}
                className="flex items-center gap-3 rounded-lg p-3 text-sm"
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
              </Link>
            );
          })}
        </div>
      </nav>
    </div>
  );
}
