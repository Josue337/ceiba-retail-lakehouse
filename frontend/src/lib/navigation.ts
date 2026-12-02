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
    description: "Comportamiento y frecuencia de compra",
  },
  {
    label: "Productos",
    href: "/productos",
    icon: Package,
    description: "Productos, categorías y marcas",
  },
  {
    label: "Pagos",
    href: "/pagos",
    icon: CreditCard,
    description: "Distribución de medios de pago",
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
    description: "Arquitectura y procesamiento de datos",
  },
];
