import type { Question } from "../schema";
import { answerMessage } from "../engine/messages";
import { formatDateText } from "@/shared/components/fields/parsers";

/** Friendlier text for an error code of one question (falls back to the generic message). */
export function describeError(q: Question, code: string): string {
  const v = q.validation ?? {};
  switch (code) {
    case "required":
      if (q.system === "declaration") return "Tick the declaration to continue.";
      if (q.type === "education" || q.type === "experience") {
        return "Add at least one entry and fill in every required field.";
      }
      return answerMessage(code);
    case "min_length":
      return v.minLength !== undefined
        ? `Enter at least ${v.minLength} characters.`
        : answerMessage(code);
    case "max_length":
      return v.maxLength !== undefined
        ? `Enter at most ${v.maxLength} characters.`
        : q.type === "paragraph"
          ? "Enter at most 2000 characters."
          : answerMessage(code);
    case "pattern":
      return (
        v.patternMessage?.trim() ||
        (v.domainHint ? `Enter a ${v.domainHint} link.` : answerMessage(code))
      );
    case "min":
      return v.min !== undefined
        ? `Enter a number of ${v.min} or more.`
        : q.type === "linear_scale"
          ? "Pick a value on the scale."
          : answerMessage(code);
    case "max":
      return v.max !== undefined
        ? `Enter a number of ${v.max} or less.`
        : q.type === "linear_scale"
          ? "Pick a value on the scale."
          : answerMessage(code);
    case "decimals":
      return v.decimals !== undefined
        ? v.decimals === 0
          ? "Enter a whole number."
          : `Use at most ${v.decimals} decimal places.`
        : answerMessage(code);
    case "min_selected":
      return `Select at least ${v.minSelected ?? 1}.`;
    case "max_selected":
      return `Select at most ${v.maxSelected ?? 1}.`;
    case "min_date":
      return v.minDate
        ? `Enter a date on or after ${formatDateText(v.minDate)}.`
        : answerMessage(code);
    case "max_date":
      return v.maxDate
        ? `Enter a date on or before ${formatDateText(v.maxDate)}.`
        : answerMessage(code);
    case "file_type":
      return `Upload ${(v.accept ?? ["pdf", "jpg", "png", "docx", "xlsx"]).map((k) => k.toUpperCase()).join(", ")} only.`;
    case "file_size":
      return `Each file must be ${v.maxSizeMb ?? 5} MB or smaller.`;
    case "max_files":
      return `Upload at most ${v.maxFiles ?? 1} file${(v.maxFiles ?? 1) === 1 ? "" : "s"}.`;
    case "min_rows":
      return `Add at least ${v.minRows ?? 1} ${v.minRows === 1 ? "entry" : "entries"}.`;
    case "invalid":
      if (q.type === "date") return "Enter a real date as DD-MM-YYYY, for example 30-11-2026.";
      if (q.system === "phone")
        return "Enter a valid phone number: 10 digits for India, or start with + and the country code.";
      if (q.type === "compensation") return "Enter the amount in whole rupees, digits only.";
      if (q.type === "linear_scale") return "Pick a value on the scale.";
      return answerMessage(code);
    case "must_be_true":
      return q.system === "declaration" ? "Tick the declaration to continue." : answerMessage(code);
    default:
      return answerMessage(code);
  }
}
