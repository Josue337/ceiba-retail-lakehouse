import {
  LayoutDashboard,
  ChartNoAxesCombined,
  Store,
  Users,
  Package,
  CreditCard,
  Target,
  Database,
} from "lucide-react";

export const navigation = [
  {
    label: "Vista general",
    href: "/",
    icon: LayoutDashboard,
    description: "Resumen de indicadores comerciales",
  },
  {
    label: "Ventas",
    href: "/ventas",
    icon: ChartNoAxesCombined,
    description: "Análisis temporal y comportamiento comercial",
  },
  {
    label: "Tiendas",
    href: "/tiendas",
    icon: Store,
    description: "Rendimiento y distribución geográfica",
  },
  {
    label: "Clientes",
    href: "/clientes",
    icon: Users,
    description: "Comportamiento y frecuencia de compra en facturas con cliente identificado",
  },
  {
    label: "Productos",
    href: "/productos",
    icon: Package,
    description: "Productos, categorías y marcas según el detalle de facturas",
  },
  {
    label: "Pagos",
    href: "/pagos",
    icon: CreditCard,
    description: "Distribución y conciliación de pagos de facturas aprobadas",
  },
  {
    label: "Metas",
    href: "/metas",
    icon: Target,
    description: "Cumplimiento de objetivos comerciales",
  },
  {
    label: "Lakehouse",
    href: "/lakehouse",
    icon: Database,
    description: "Inventario, publicaciones y trazabilidad del Data Warehouse",
  },
];
