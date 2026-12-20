/** The four sections of the job page and who gets which (client side; the server scopes every call). */
export type JobView = "overview" | "applicants" | "interviews" | "details";

export const VIEW_LABEL: Record<JobView, string> = {
  overview: "Overview",
  applicants: "Applicants",
  interviews: "Interviews",
  details: "Details",
};

export interface ViewAccess {
  /** True when the viewer sees the post only as a panel member (job.panelOnly). */
  panelOnly: boolean;
  /** applications.read held company-wide. */
  canReadApplications: boolean;
  /** interviews.view held company-wide. */
  canViewInterviews: boolean;
}

/**
 * Panel-only viewers get Interviews and Details, nothing else (decision of 15-12-2026): no Overview
 * (its funnel is applicant data), no Applicants, no Board. Staff get Applicants only with applications.read.
 */
export function allowedViews(a: ViewAccess): JobView[] {
  if (a.panelOnly) return ["interviews", "details"];
  const views: JobView[] = ["overview"];
  if (a.canReadApplications) views.push("applicants");
  if (a.canViewInterviews) views.push("interviews");
  views.push("details");
  return views;
}

/** The view to show for `?view=`: the asked one if allowed, else Applicants (staff) / Interviews (panel). */
export function resolveView(raw: string | null, allowed: readonly JobView[]): JobView {
  const asked = allowed.find((v) => v === raw);
  if (asked) return asked;
  for (const preferred of ["applicants", "interviews", "overview", "details"] as const) {
    if (allowed.includes(preferred)) return preferred;
  }
  return "details";
}

/** Route ids end up in request paths: allow only what an id can contain. */
export const SAFE_ID = /^[A-Za-z0-9_-]{1,64}$/;
