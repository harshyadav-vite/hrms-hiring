import type { NavItem } from "@/app/registry-types";

export const navItems: NavItem[] = [
  {
    id: "setup-company",
    label: "Company settings",
    to: "settings/company",
    area: "company",
    section: "Company and messages",
    order: 10,
    icon: "Building2",
    permission: "companies.manage",
  },
  {
    id: "setup-smtp",
    label: "Mail server",
    to: "settings/smtp",
    area: "company",
    section: "Company and messages",
    order: 20,
    icon: "Server",
    permission: "senders.manage",
  },
  {
    id: "setup-senders",
    label: "Senders",
    to: "settings/senders",
    area: "company",
    section: "Company and messages",
    order: 30,
    icon: "Send",
    permission: "senders.manage",
  },
];
