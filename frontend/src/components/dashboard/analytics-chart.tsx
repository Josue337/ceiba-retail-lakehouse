"use client";

import dynamic from "next/dynamic";
import { useEffect, useRef } from "react";
import type { EChartsOption, EChartsType, ECElementEvent } from "echarts";
import { useTheme } from "@/hooks/use-theme";

const ReactECharts = dynamic(
  () => import("echarts-for-react"),
  {
    ssr: false,
    loading: () => (
      <div role="status" className="py-5 text-sm">
        Cargando visualización...
      </div>
    ),
  }
);

export default function AnalyticsChart({
  option,
  height = 250,
  onSelect,
}: {
  option: EChartsOption;
  height?: number;
  onSelect?: (index: number) => void;
}) {
  const { colors } = useTheme();
  const container = useRef<HTMLDivElement>(null);
  const chart = useRef<EChartsType | null>(null);

  useEffect(() => {
    if (!container.current) return;

    // App Router can restore charts from its activity cache at a different width.
    const observer = new ResizeObserver(([entry]) => {
      const instance = chart.current;
      const width = entry.contentRect.width;
      if (instance && !instance.isDisposed() && width > 0 &&
          instance.getWidth() !== Math.round(width)) {
        instance.resize({ width: Math.round(width) });
      }
    });
    observer.observe(container.current);
    return () => observer.disconnect();
  }, []);

  return (
    <div ref={container} className="min-w-0">
      <ReactECharts
        option={{
          backgroundColor: "transparent",
          textStyle: {
            color: colors.text,
          },
          ...option,
          animation: false,
          aria: { enabled: true, decal: { show: false } },
        }}
        style={{
          height,
          width: "100%",
        }}
        onChartReady={(instance: EChartsType) => {
          chart.current = instance;
        }}
        autoResize={false}
        onEvents={onSelect ? {
          click: (event: ECElementEvent) => {
            if (event.componentType === "series") onSelect(event.dataIndex);
          },
        } : undefined}
        notMerge
        opts={{ renderer: "canvas" }}
      />
    </div>
  );
}
