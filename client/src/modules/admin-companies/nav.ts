import type { NavItem } from "@/app/registry-types";

export const navItems: NavItem[] = [
  {
    id: "admin-companies",
    label: "Companies",
    to: "companies",
    area: "admin",
    section: "Administration",
    order: 10,
    icon: "Building2",
    permission: "companies.create",
  },
];
