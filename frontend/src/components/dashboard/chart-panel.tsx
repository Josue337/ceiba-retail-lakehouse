"use client";

import type { ReactNode } from "react";
import { useTheme } from "@/hooks/use-theme";

interface ChartPanelProps {
  title: string;
  description?: string;
  children: ReactNode;
  className?: string;
}

export default function ChartPanel({
  title,
  description,
  children,
  className = "",
}: ChartPanelProps) {
  const { colors } = useTheme();

  return (
    <section
      className={`min-w-0 rounded-xl border p-5 sm:p-6 ${className}`}
      style={{
        backgroundColor: colors.panel,
        borderColor: colors.border,
      }}
    >
      <h2
        className="text-lg font-semibold"
        style={{ color: colors.heading }}
      >
        {title}
      </h2>

      {description && (
        <p className="mt-1 text-xs opacity-70">
          {description}
        </p>
      )}

      <div className="mt-5">{children}</div>
    </section>
  );
}
