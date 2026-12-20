import type { StatusSection } from "@/app/registry-types";
import { OfferStatusSection } from "./OfferStatusSection";

/** The `offer` section of the candidate status page (U20 hosts it; provider id `offer`, order 30). */
export const statusSections: StatusSection[] = [
  {
    id: "offer",
    order: 30,
    Component: ({ token, data, refresh, reasonOptions }) => (
      <OfferStatusSection
        token={token}
        data={data}
        refresh={refresh}
        reasonOptions={reasonOptions?.offerDecline}
      />
    ),
  },
];
