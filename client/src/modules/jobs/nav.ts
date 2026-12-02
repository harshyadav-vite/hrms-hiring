import type { NavItem } from "@/app/registry-types";

export const navItems: NavItem[] = [
  {
    id: "jobs",
    label: "Jobs",
    to: "jobs",
    area: "company",
    section: "Hiring",
    order: 20,
    icon: "Briefcase",
    permission: "jobs.view",
  },
];
