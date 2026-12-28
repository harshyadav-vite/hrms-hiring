import { render, screen } from "@testing-library/react";
import { TONES } from "@/theme/tokens";
import {
  STATUS_KINDS,
  STATUS_MAPS,
  StatusBadge,
  isKnownStatus,
  sentenceCase,
  statusLabel,
  statusLook,
  statusOptions,
  type StatusKind,
} from ".";

const entries = STATUS_KINDS.flatMap((kind) =>
  Object.keys(STATUS_MAPS[kind]).map((value) => [kind, value] as const),
);

describe("status maps", () => {
  it("covers every entity of the plan", () => {
    expect([...STATUS_KINDS].sort()).toEqual(
      [
        "requisition",
        "job",
        "application",
        "interview",
        "answer",
        "decision",
        "attendance",
        "documentItem",
        "documentRequest",
        "offerLetter",
        "offerTemplate",
        "message",
        "senderTest",
        "blacklist",
        "active",
        "health",
        "scoreRow",
      ].sort(),
    );
  });

  it.each(entries)("%s / %s resolves to a known tone and a staff label", (kind, value) => {
    expect(isKnownStatus(kind, value)).toBe(true);
    const found = statusLook(kind, value);
    expect(TONES).toContain(found.tone);
    expect(found.label).toMatch(/^[A-Z]/);
    expect(found.label).not.toContain("_");
  });

  it("every label is unique within its entity (one name per status)", () => {
    for (const kind of STATUS_KINDS) {
      const labels = Object.values(STATUS_MAPS[kind]).map((l) => l.label);
      expect(new Set(labels).size).toBe(labels.length);
    }
  });

  it.each<[StatusKind, string, string, string]>([
    ["requisition", "approved", "success", "Approved"],
    ["requisition", "submitted", "warning", "Waiting for approval"],
    ["job", "published", "success", "Published"],
    ["job", "approved", "info", "Approved"],
    ["job", "in_review", "warning", "In review"],
    ["job", "paused", "accent", "Paused"],
    ["job", "draft", "neutral", "Draft"],
    ["job", "closed", "neutral", "Closed"],
    ["application", "hired", "success", "Hired"],
    ["application", "rejected", "danger", "Rejected"],
    ["application", "withdrawn", "neutral", "Withdrawn"],
    ["interview", "scheduled", "info", "Scheduled"],
    ["interview", "postponed", "warning", "Postponed"],
    ["interview", "cancelled", "neutral", "Cancelled"],
    ["answer", "awaiting", "info", "Awaiting answer"],
    ["answer", "confirmed", "success", "Confirmed"],
    ["answer", "declined", "danger", "Declined"],
    ["decision", "qualified", "success", "Qualified"],
    ["decision", "not_qualified", "danger", "Not qualified"],
    ["decision", "on_hold", "warning", "On hold"],
    ["attendance", "present", "success", "Present"],
    ["attendance", "absent", "danger", "Absent"],
    ["documentItem", "uploaded", "info", "Uploaded"],
    ["documentItem", "verified", "success", "Verified"],
    ["documentItem", "needs_reupload", "danger", "Needs re-upload"],
    ["documentRequest", "sent", "info", "Waiting for the candidate"],
    ["documentRequest", "submitted", "warning", "Submitted to check"],
    ["offerLetter", "declined", "danger", "Declined"],
    ["offerLetter", "withdrawn", "neutral", "Withdrawn"],
    ["message", "queued", "info", "Queued"],
    ["message", "sent", "success", "Sent"],
    ["message", "failed", "danger", "Failed"],
    ["senderTest", "not_tested", "neutral", "Not tested"],
    ["blacklist", "active", "danger", "Blocked"],
    ["active", "active", "success", "Active"],
    ["active", "inactive", "neutral", "Inactive"],
    ["health", "ok", "success", "OK"],
    ["scoreRow", "unsaved", "warning", "Unsaved"],
    ["scoreRow", "did_not_take", "neutral", "Did not take the test"],
  ])("%s / %s is %s ('%s')", (kind, value, tone, label) => {
    expect(statusLook(kind, value)).toEqual({ tone, label });
  });
});

describe("custom stages", () => {
  it("are info with the label the caller supplies", () => {
    expect(statusLook("application", "custom:abc", { label: "Phone screen" })).toEqual({
      tone: "info",
      label: "Phone screen",
    });
    expect(statusLook("application", "custom:abc").label).toBe("Custom stage");
    expect(isKnownStatus("application", "custom:abc")).toBe(true);
  });
});

describe("unknown values", () => {
  it("fall back to a neutral sentence-case chip and warn in development", () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    expect(statusLook("job", "WAITING_FOR_LEGAL")).toEqual({
      tone: "neutral",
      label: "Waiting for legal",
    });
    expect(warn).toHaveBeenCalledTimes(1);
    statusLook("job", "WAITING_FOR_LEGAL");
    expect(warn).toHaveBeenCalledTimes(1);
    warn.mockRestore();
  });
  it("renders a neutral chip for an unknown value", () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    render(<StatusBadge kind="message" value="bounced_back" />);
    const chip = screen.getByText("Bounced back");
    expect(chip).toHaveAttribute("data-tone", "neutral");
    warn.mockRestore();
  });
  it("does not treat inherited object keys as known", () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    expect(statusLook("active", "constructor").tone).toBe("neutral");
    warn.mockRestore();
  });
  it("sentenceCase handles case, separators and empties", () => {
    expect(sentenceCase("NOT_qualified")).toBe("Not qualified");
    expect(sentenceCase("on-hold")).toBe("On hold");
    expect(sentenceCase("")).toBe("");
  });
});

describe("StatusBadge and helpers", () => {
  it("renders the label with its tone", () => {
    render(<StatusBadge kind="job" value="published" />);
    expect(screen.getByText("Published")).toHaveAttribute("data-tone", "success");
  });
  it("lets the caller override the label but keeps the tone", () => {
    render(<StatusBadge kind="offerLetter" value="released" label="Waiting for your answer" />);
    expect(screen.getByText("Waiting for your answer")).toHaveAttribute("data-tone", "info");
  });
  it("statusLabel and statusOptions follow the map order", () => {
    expect(statusLabel("decision", "on_hold")).toBe("On hold");
    expect(statusOptions("active")).toEqual([
      { value: "active", label: "Active" },
      { value: "inactive", label: "Inactive" },
    ]);
  });
});
