import type { StatusSection } from "@/app/registry-types";
import { StatusInterviewsSectionView } from "./components/StatusInterviewsSection";

/**
 * The candidate status page's `interviews` section (U20 hosts the page and merges every
 * `modules/<m>/statusSections.tsx`). Provider id and order match the server (CONTRACTS 4.23).
 */
export const statusSections: StatusSection[] = [
  {
    id: "interviews",
    order: 10,
    Component: ({ token, data, refresh, reasonOptions }) => (
      <StatusInterviewsSectionView
        token={token}
        data={data}
        refresh={refresh}
        reasonOptions={reasonOptions?.interviewCantAttend}
      />
    ),
  },
];
