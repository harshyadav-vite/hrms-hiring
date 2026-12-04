import type { StatusSection } from "@/app/registry-types";
import { DocumentsStatusSection } from "./DocumentsStatusSection";

/** The `documents` section of the candidate status page (U20 hosts it; provider id `documents`, order 20). */
export const statusSections: StatusSection[] = [
  {
    id: "documents",
    order: 20,
    Component: ({ token, data, refresh }) => (
      <DocumentsStatusSection token={token} data={data} refresh={refresh} />
    ),
  },
];
