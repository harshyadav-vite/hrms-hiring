import { PageHeader } from "@/shared/components/PageHeader";
import { InterviewsGrid } from "../components/InterviewsGrid";

/** Every interview the user may see, in one grid (the same grid sits on each job page). */
export default function InterviewsPage() {
  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        title="Interviews"
        subtitle="Scheduled interviews and whether each candidate has confirmed. Declined rows are red."
      />
      <div className="min-h-0 flex-1">
        <InterviewsGrid />
      </div>
    </div>
  );
}
