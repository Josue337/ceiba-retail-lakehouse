import type { Metadata } from "next";
import "./globals.css";
import { DashboardProvider } from "@/components/layout/dashboard-provider";
import DashboardShell from "@/components/layout/dashboard-shell";

export const metadata: Metadata = {
  title: "Ceiba Retail Analytics",
  description: "Plataforma de inteligencia comercial basada en una arquitectura Lakehouse en AWS.",
  applicationName: "Ceiba Retail Analytics",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html
      lang="es-CO"
      className="h-full antialiased"
    >
      <body className="min-h-full flex flex-col">
        <DashboardProvider>
          <DashboardShell>{children}</DashboardShell>
        </DashboardProvider>
      </body>
    </html>
  );
}
