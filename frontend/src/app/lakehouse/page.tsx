import ChartPanel from "@/components/dashboard/chart-panel";

export default function Page() {
  return (
    <ChartPanel
      title="Arquitectura Lakehouse"
      description="Estado de las capas y procesos de integración."
    >
      <div className="flex min-h-64 items-center justify-center text-sm opacity-60">
        Módulo en desarrollo
      </div>
    </ChartPanel>
  );
}
