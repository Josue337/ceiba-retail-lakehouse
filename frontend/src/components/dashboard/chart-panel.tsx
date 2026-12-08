"use client";

import type { ReactNode } from "react";
import { useTheme } from "@/hooks/use-theme";

interface ChartPanelProps {
  title: string;
  description?: string;
  children: ReactNode;
  className?: string;
  panelKey?: string;
}

export default function ChartPanel({
  title,
  description,
  children,
  className = "",
  panelKey,
}: ChartPanelProps) {
  const { colors } = useTheme();

  return (
    <section
      data-report-panel={panelKey}
      className={`report-panel ${className}`}
      style={{
        backgroundColor: colors.panel,
        borderColor: colors.border,
      }}
    >
      <h2
        className="report-panel-title"
        style={{ color: colors.heading }}
      >
        {title}
      </h2>

      {description && (
        <p className="report-panel-description">
          {description}
        </p>
      )}

      <div className="report-panel-body">{children}</div>
    </section>
  );
}
