import type { NavItem } from "@/app/registry-types";

export const navItems: NavItem[] = [
  {
    id: "blacklist",
    label: "Blacklist",
    to: "blacklist",
    area: "company",
    section: "Hiring",
    order: 70,
    icon: "Ban",
    permission: "blacklist.manage",
  },
];
