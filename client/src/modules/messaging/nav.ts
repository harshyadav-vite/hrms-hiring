import type { NavItem } from "@/app/registry-types";

export const navItems: NavItem[] = [
  {
    id: "setup-email-templates",
    label: "Email templates",
    to: "settings/email-templates",
    area: "company",
    section: "Setup",
    order: 40,
    icon: "Mail",
    permission: "email_templates.manage",
  },
];
