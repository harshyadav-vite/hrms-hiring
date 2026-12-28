import type { NavItem } from "@/app/registry-types";

export const navItems: NavItem[] = [
  {
    id: "masters",
    label: "Masters",
    to: "settings/masters/departments",
    area: "company",
    section: "Hiring setup",
    order: 50,
    icon: "Database",
    permission: "masters.view",
  },
];
