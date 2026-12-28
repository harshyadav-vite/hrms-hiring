import type { NavItem } from "@/app/registry-types";

export const navItems: NavItem[] = [
  {
    id: "admin-users",
    label: "Users",
    to: "users",
    area: "admin",
    section: "Administration",
    order: 20,
    icon: "Users",
    permission: "users.manage",
  },
];
