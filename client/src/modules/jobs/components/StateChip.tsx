import { createChoiceChip } from "@/shared/components/chips";

/** The job post state as a chip: a word and a colour, never colour alone. */
export const JobStateChip = createChoiceChip("state", {
  draft: { label: "Draft", tone: "neutral" },
  in_review: { label: "In review", tone: "warning" },
  approved: { label: "Approved", tone: "info" },
  published: { label: "Published", tone: "success" },
  paused: { label: "Paused", tone: "accent" },
  closed: { label: "Closed", tone: "neutral" },
  archived: { label: "Archived", tone: "neutral" },
});

export const STATE_OPTIONS = [
  { value: "draft", label: "Draft" },
  { value: "in_review", label: "In review" },
  { value: "approved", label: "Approved" },
  { value: "published", label: "Published" },
  { value: "paused", label: "Paused" },
  { value: "closed", label: "Closed" },
  { value: "archived", label: "Archived" },
];
