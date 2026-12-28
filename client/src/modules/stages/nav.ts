import type { NavItem } from "@/app/registry-types";

export const navItems: NavItem[] = [
  {
    id: "stages",
    label: "Pipeline stages",
    to: "settings/stages",
    area: "company",
    section: "Hiring setup",
    order: 10,
    icon: "Workflow",
    permission: "stages.manage",
  },
];
