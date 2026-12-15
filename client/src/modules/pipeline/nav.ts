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
  {
    id: "setup-applicant-tags",
    label: "Applicant tags",
    to: "settings/tags",
    area: "company",
    section: "Setup",
    order: 28,
    icon: "Tags",
    permission: "applications.tags.manage",
  },
];
