import ChartPanel from "@/components/dashboard/chart-panel";

export default function Page() {
  return (
    <ChartPanel
      title="Análisis de clientes"
      description="Clientes únicos, frecuencia de compra y ticket promedio."
    >
      <div className="flex min-h-64 items-center justify-center text-sm opacity-60">
        Módulo en desarrollo
      </div>
    </ChartPanel>
  );
}
