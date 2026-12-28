import type { ComponentType } from "react";
import type { IconName } from "@/shared/icons";

/**
 * Types for registration by file (CONTRACTS 9.4 and 9.5). A module adds screens by exporting from
 * `modules/<m>/routes.tsx`, `nav.ts` and `commands.ts`; nobody edits a central list.
 */

export type RouteArea = "company" | "admin" | "public" | "auth" | "print" | "staff";

export interface ModuleRoute {
  /**
   * company: relative to /c/:company/ (e.g. "requisitions/:id")
   * admin:   relative to /admin/
   * public | auth | print | staff: absolute (e.g. "/login", "/account")
   */
  path: string;
  /**
   * "staff" (added by U02, additive to CONTRACTS 9.4): signed-in screens that belong to no company,
   * rendered inside AppLayout at an absolute path, e.g. "/account".
   */
  area: RouteArea;
  /** Any-of permission keys. Company keys for "company"; global keys for "admin". */
  permission?: string | string[];
  /** Document title and the text announced on navigation (accessibility guide, section 4). */
  title: string;
  /** Lazy page: `() => import("./pages/RequisitionsPage")` (default export). */
  load: () => Promise<{ default: ComponentType }>;
}

/**
 * Menu groups, by task (v1.7). "Main" holds Home and has no heading. The setup groups fold away
 * (see SECTION_META in registry.ts).
 */
export type NavSection =
  "Main" | "Hiring" | "Interviews" | "Hiring setup" | "Company and messages" | "Administration";

export interface NavItem {
  id: string;
  label: string;
  /**
   * Where it goes, written like a ModuleRoute path: relative to the area root ("requisitions" under
   * /c/<company>/ or "users" under /admin/). A path starting with "/c/" or "/admin" is used as is.
   */
  to: string;
  area: "company" | "admin";
  section: NavSection;
  order: number;
  icon: IconName;
  permission?: string | string[];
}

/** An entry in the Ctrl+K command palette, from `modules/<m>/commands.ts`. */
export interface ModuleCommand {
  id: string;
  label: string;
  /** Same form as NavItem.to for the current company. */
  to?: string;
  run?: () => void;
  permission?: string | string[];
}

// ---------------------------------------------------------------------------------------------
// CONTRACTS 9.5 composition registries. The hosts live in later units; the shapes are fixed here.
// ---------------------------------------------------------------------------------------------

/** Placeholders until the owning unit's hooks file merges (U12 jobs.ts, U16 applications.ts). */
export interface JobDetail {
  id: string;
  [field: string]: unknown;
}
export interface ApplicationRow {
  id: string;
  [field: string]: unknown;
}
export interface ApplicationDetail {
  id: string;
  [field: string]: unknown;
}

/** CONTRACTS 4.16. */
export type EmailType =
  | "otp_code"
  | "application_received"
  | "interview_invitation"
  | "interview_changed"
  | "interview_reminder"
  | "documents_requested"
  | "documents_reupload"
  | "documents_reminder"
  | "offer_letter"
  | "rejection"
  | "staff_password_reset"
  | "staff_new_device"
  | "staff_notification";

/** CONTRACTS 3 and 9.6 (structurally identical to the types U03 exports). */
export interface BulkResult {
  succeeded: number;
  failed: number;
  results: Array<{ id: string; ok: boolean; code?: string; detail?: string }>;
  jobRunId?: string;
}
export type Selection =
  | { mode: "ids"; ids: string[] }
  | { mode: "filter"; filter: Record<string, string>; count: number };

export type JobBuilderTab =
  "details" | "form" | "test-set" | "panel" | "documents" | "offer-settings";

export interface JobBuilderSectionProps {
  company: string;
  jobId: string;
  job: JobDetail;
  readOnly: boolean;
  onDirtyChange(dirty: boolean): void;
  /**
   * Optional. Report a short reason (non-null) while the section holds edits that leaving the tab
   * would LOSE, because they are not autosaved (for example review-gated edits on an approved post);
   * report null once there are none. The host then asks before Next, the tab strip or leaving the
   * builder. Edits that autosave on unmount are not "blocking".
   */
  onBlockingChange?(reason: string | null): void;
}
export interface JobBuilderSection {
  id: string;
  tab: JobBuilderTab;
  order: number;
  title: string;
  permission?: string | string[];
  Component: (p: JobBuilderSectionProps) => React.JSX.Element;
  Preview?: (p: JobBuilderSectionProps) => React.JSX.Element;
}

export interface ApplicantTabProps {
  company: string;
  applicationId: string;
  application: ApplicationDetail;
}
export interface ApplicantTab {
  id: string;
  label: string;
  order: number;
  permission?: string | string[];
  Component: (p: ApplicantTabProps) => React.JSX.Element;
}

export interface ApplicantAction {
  id: string;
  label: string;
  order: number;
  permission: string | string[];
  /** true = allowed; a string is the reason shown when the action is disabled. */
  eligible: (a: ApplicationRow) => true | string;
  /** Shows the (i) sent-history icon beside the button. */
  sendsEmailType?: EmailType;
  Single?: ComponentType<{
    company: string;
    application: ApplicationRow;
    onDone(): void;
    onClose(): void;
  }>;
  Bulk?: ComponentType<{
    company: string;
    selection: Selection;
    rows: ApplicationRow[];
    onDone(r: BulkResult): void;
    onClose(): void;
  }>;
}

export interface StatusSection {
  id: string;
  order: number;
  Component: (p: {
    token: string;
    data: unknown;
    refresh(): void;
    /** Reason lists the candidate may pick from (U54); absent in older payloads. */
    reasonOptions?: PublicReasonOptions | undefined;
  }) => React.JSX.Element;
}

/** Active labels of the candidate-facing reason lists, from the status payload (text only, no ids). */
export interface PublicReasonOptions {
  offerDecline: string[];
  candidateWithdraw: string[];
  interviewCantAttend: string[];
}

export interface PrintView {
  id: string;
  Component: ComponentType;
}
