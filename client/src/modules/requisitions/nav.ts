import type { NavItem } from "@/app/registry-types";

export const navItems: NavItem[] = [
  {
    id: "requisitions",
    label: "Requisitions",
    to: "requisitions",
    area: "company",
    section: "Hiring",
    order: 10,
    icon: "ClipboardList",
    permission: "requisitions.view",
  },
];
