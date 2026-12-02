import type { NavItem } from "@/app/registry-types";

export const navItems: NavItem[] = [
  {
    id: "applicants",
    label: "Applicants",
    to: "applicants",
    area: "company",
    section: "Hiring",
    order: 30,
    icon: "Users",
    permission: "applications.read",
  },
];
