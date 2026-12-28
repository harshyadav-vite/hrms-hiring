import type { Tone } from "@/theme/tokens";

/**
 * One map per entity: value -> { tone, label }. Every screen reads these (via `StatusBadge` or
 * `statusLook`); no screen keeps its own copy. Tone meaning (v1.7 plan, section 4):
 *   success = done or live            info    = moving, or waiting on someone outside
 *   warning = waiting on us           danger  = negative or failed
 *   neutral = off, closed, nothing yet  accent = a deliberate pause or special case
 * The column that shows them is always called "Status".
 */
export interface StatusLook {
  tone: Tone;
  label: string;
}

const look = (tone: Tone, label: string): StatusLook => ({ tone, label });

export const STATUS_MAPS = {
  /** Requisition state. */
  requisition: {
    draft: look("neutral", "Draft"),
    submitted: look("warning", "Waiting for approval"),
    approved: look("success", "Approved"),
    returned: look("warning", "Returned"),
    closed: look("neutral", "Closed"),
  },
  /** Job post state. "Approved" is not live yet, so it is info; Published is the live one. */
  job: {
    draft: look("neutral", "Draft"),
    in_review: look("warning", "In review"),
    approved: look("info", "Approved"),
    published: look("success", "Published"),
    paused: look("accent", "Paused"),
    closed: look("neutral", "Closed"),
    archived: look("neutral", "Archived"),
  },
  /** Core application stages. `custom:<id>` is handled by the lookup (info, caller's label). */
  application: {
    applied: look("neutral", "Applied"),
    screening: look("info", "Screening"),
    shortlisted: look("info", "Shortlisted"),
    interview: look("info", "Interview"),
    documents: look("info", "Documents"),
    offer: look("info", "Offer"),
    hired: look("success", "Hired"),
    rejected: look("danger", "Rejected"),
    withdrawn: look("neutral", "Withdrawn"),
    offer_declined: look("danger", "Offer declined"),
  },
  /** Interview state. */
  interview: {
    scheduled: look("info", "Scheduled"),
    postponed: look("warning", "Postponed"),
    cancelled: look("neutral", "Cancelled"),
    completed: look("success", "Completed"),
  },
  /** The candidate's answer to an interview invitation (a column called "Candidate's answer"). */
  answer: {
    awaiting: look("info", "Awaiting answer"),
    confirmed: look("success", "Confirmed"),
    declined: look("danger", "Declined"),
  },
  /** Panel decision after an interview. */
  decision: {
    qualified: look("success", "Qualified"),
    not_qualified: look("danger", "Not qualified"),
    on_hold: look("warning", "On hold"),
  },
  /** Attendance on the interview day. */
  attendance: {
    present: look("success", "Present"),
    absent: look("danger", "Absent"),
  },
  /** One document the candidate has to supply. */
  documentItem: {
    waiting: look("neutral", "Waiting"),
    uploaded: look("info", "Uploaded"),
    verified: look("success", "Verified"),
    needs_reupload: look("danger", "Needs re-upload"),
  },
  /** A document request sent to a candidate. */
  documentRequest: {
    sent: look("info", "Waiting for the candidate"),
    submitted: look("warning", "Submitted to check"),
    sent_back: look("danger", "Sent back"),
    verified: look("success", "Verified"),
    cancelled: look("neutral", "Cancelled"),
  },
  /** Offer letter as staff see it (the candidate side keeps its own wording, same tones). */
  offerLetter: {
    released: look("info", "Released, awaiting answer"),
    accepted: look("success", "Accepted"),
    declined: look("danger", "Declined"),
    withdrawn: look("neutral", "Withdrawn"),
    superseded: look("neutral", "Replaced by a revision"),
  },
  /** Result of the checks on an offer letter template. */
  offerTemplate: {
    ok: look("success", "Passed the checks"),
    draft: look("warning", "Draft placeholder"),
    failed: look("danger", "Did not pass"),
  },
  /** A sent email or WhatsApp message. */
  message: {
    queued: look("info", "Queued"),
    sending: look("info", "Sending"),
    sent: look("success", "Sent"),
    failed: look("danger", "Failed"),
    channel_off: look("neutral", "Channel off"),
  },
  /** Last test of a sender or mail server. */
  senderTest: {
    passed: look("success", "Test passed"),
    failed: look("danger", "Test failed"),
    not_tested: look("neutral", "Not tested"),
  },
  /** Blacklist entry: Blocked while it counts, Removed once lifted. */
  blacklist: {
    active: look("danger", "Blocked"),
    removed: look("neutral", "Removed"),
  },
  /** Anything that can be switched on and off (masters, tags, stages, users, companies). */
  active: {
    active: look("success", "Active"),
    inactive: look("neutral", "Inactive"),
  },
  /** System health checks and background job results. */
  health: {
    ok: look("success", "OK"),
    running: look("info", "Running"),
    failed: look("danger", "Failed"),
    error: look("danger", "Error"),
    unreachable: look("danger", "Unreachable"),
    missing: look("danger", "Missing"),
    late: look("warning", "Late"),
    stale: look("warning", "Out of date"),
    none: look("warning", "None yet"),
    unknown: look("neutral", "Unknown"),
    open: look("danger", "Open"),
    retry_pending: look("info", "Retry pending"),
    retried: look("warning", "Retried"),
    resolved: look("success", "Resolved"),
  },
  /** A row of the test score grid and the day sheet's test result. */
  scoreRow: {
    saved: look("success", "Saved"),
    corrected: look("info", "Corrected"),
    unsaved: look("warning", "Unsaved"),
    marks: look("info", "Marks entered"),
    did_not_take: look("neutral", "Did not take the test"),
  },
} as const satisfies Record<string, Record<string, StatusLook>>;

export type StatusKind = keyof typeof STATUS_MAPS;
export type StatusValue<K extends StatusKind> = keyof (typeof STATUS_MAPS)[K] & string;

export const STATUS_KINDS = Object.keys(STATUS_MAPS) as StatusKind[];
