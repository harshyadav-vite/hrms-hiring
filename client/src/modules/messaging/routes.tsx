import type { ModuleRoute } from "@/app/registry-types";

// Messaging (U17): email templates (J01), send log, WhatsApp settings (built, switched off).
export const routes: ModuleRoute[] = [
  {
    path: "settings/email-templates",
    area: "company",
    permission: "email_templates.manage",
    title: "Email templates",
    load: () => import("./pages/EmailTemplatesPage"),
  },
];
