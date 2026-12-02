"use client";

import dynamic from "next/dynamic";
import type { EChartsOption } from "echarts";
import { useTheme } from "@/hooks/use-theme";

const ReactECharts = dynamic(
  () => import("echarts-for-react"),
  {
    ssr: false,
    loading: () => (
      <div className="flex h-80 items-center justify-center text-sm opacity-60">
        Cargando visualización...
      </div>
    ),
  }
);

export default function AnalyticsChart({
  option,
  height = 320,
}: {
  option: EChartsOption;
  height?: number;
}) {
  const { colors } = useTheme();

  return (
    <ReactECharts
      option={{
        backgroundColor: "transparent",
        textStyle: {
          color: colors.text,
        },
        ...option,
      }}
      style={{
        height,
        width: "100%",
      }}
      notMerge
      opts={{ renderer: "canvas" }}
    />
  );
}
