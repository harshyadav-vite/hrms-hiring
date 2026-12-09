import type { ApplicantTab } from "@/app/registry-types";
import type { ApplicationDetail } from "@/api/hooks/applications";
import { OfferTab } from "./OfferTab";

/** The Offer tab of the applicant card, slot 80 (CONTRACTS section 11). `offers.view` is not a panel key. */
export const applicantTabs: ApplicantTab[] = [
  {
    id: "offer",
    label: "Offer",
    order: 80,
    permission: "offers.view",
    Component: ({ company, application }) => (
      <OfferTab company={company} application={application as unknown as ApplicationDetail} />
    ),
  },
];
