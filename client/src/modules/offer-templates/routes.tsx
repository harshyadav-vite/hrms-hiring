import type { ModuleRoute } from "@/app/registry-types";

// Only lazy loaders and metadata here: this file is imported eagerly by the registry.
export const routes: ModuleRoute[] = [
  {
    path: "settings/offer-templates",
    area: "company",
    permission: ["offer_templates.manage", "offers.view"],
    title: "Offer letter templates",
    load: () => import("./pages/OfferTemplatesPage"),
  },
];
