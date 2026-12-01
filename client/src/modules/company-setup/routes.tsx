import type { ModuleRoute } from "@/app/registry-types";

// Company setup (U05). Technical admin only: companies.manage (profile, branding, domains, origins)
// and senders.manage (mail server, senders).
export const routes: ModuleRoute[] = [
  {
    path: "settings/company",
    area: "company",
    permission: "companies.manage",
    title: "Company settings",
    load: () => import("./pages/CompanySettingsPage"),
  },
  {
    path: "settings/smtp",
    area: "company",
    permission: "senders.manage",
    title: "Mail server",
    load: () => import("./pages/SmtpSettingsPage"),
  },
  {
    path: "settings/senders",
    area: "company",
    permission: "senders.manage",
    title: "Senders",
    load: () => import("./pages/SendersPage"),
  },
];
