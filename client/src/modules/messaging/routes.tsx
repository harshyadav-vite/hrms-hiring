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
  {
    // The (i) icon's "View message" link lands here with ?message=<id> (AS-41).
    path: "settings/send-log",
    area: "company",
    permission: "messages.log.view",
    title: "Send log",
    load: () => import("./pages/SendLogPage"),
  },
];
