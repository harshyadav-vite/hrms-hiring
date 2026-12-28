import type { NavItem } from "@/app/registry-types";

export const navItems: NavItem[] = [
  {
    id: "offer-templates",
    label: "Offer letter templates",
    to: "settings/offer-templates",
    area: "company",
    section: "Hiring setup",
    order: 40,
    icon: "FileSignature",
    permission: ["offer_templates.manage", "offers.view"],
  },
];
