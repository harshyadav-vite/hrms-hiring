import type { NavItem } from "@/app/registry-types";

export const navItems: NavItem[] = [
  {
    id: "admin-users",
    label: "Users",
    to: "users",
    area: "admin",
    section: "Admin",
    order: 10,
    icon: "Users",
    permission: "users.manage",
  },
];
