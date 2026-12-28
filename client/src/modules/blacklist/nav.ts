import type { NavItem } from "@/app/registry-types";

export const navItems: NavItem[] = [
  {
    id: "blacklist",
    label: "Blacklist",
    to: "blacklist",
    area: "company",
    section: "Hiring setup",
    order: 60,
    icon: "Ban",
    permission: "blacklist.manage",
  },
];
