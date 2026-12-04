import type { NavItem } from "@/app/registry-types";

export const navItems: NavItem[] = [
  {
    id: "interviews",
    label: "Interviews",
    to: "interviews",
    area: "company",
    section: "Interviews",
    order: 10,
    icon: "CalendarDays",
    permission: "interviews.view",
  },
];
