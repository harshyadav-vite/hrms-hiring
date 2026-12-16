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
  {
    id: "rehire-defaults",
    label: "Rehire defaults",
    to: "settings/rehire-defaults",
    area: "company",
    section: "Setup",
    order: 26,
    icon: "RefreshCw",
    permission: "jobs.defaults.manage",
  },
];
