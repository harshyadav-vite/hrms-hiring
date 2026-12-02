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
  {
    id: "setup-send-log",
    label: "Send log",
    to: "settings/send-log",
    area: "company",
    section: "Setup",
    order: 50,
    icon: "ScrollText",
    permission: "messages.log.view",
  },
  {
    id: "setup-whatsapp",
    label: "WhatsApp",
    to: "settings/whatsapp",
    area: "company",
    section: "Setup",
    order: 60,
    icon: "MessageSquare",
    permission: "whatsapp.manage",
  },
];
