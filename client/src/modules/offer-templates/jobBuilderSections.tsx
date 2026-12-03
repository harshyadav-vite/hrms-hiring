import type { JobBuilderSection } from "@/app/registry-types";
import OfferTemplateSection from "./OfferTemplateSection";

// Tab 6, above U12's settings block (order 50). Team only, so no candidate Preview.
export const jobBuilderSections: JobBuilderSection[] = [
  {
    id: "offer-template",
    tab: "offer-settings",
    order: 20,
    title: "Offer letter template",
    permission: ["offers.view", "offer_templates.manage"],
    Component: (p) => <OfferTemplateSection {...p} />,
  },
];
