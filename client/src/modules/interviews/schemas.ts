import { z } from "zod";
import { isFutureIst, minutesOf } from "./time";

const EMAIL = /^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+$/;

/** "a@x.com, b@x.com" -> ["a@x.com","b@x.com"]; blanks dropped. */
export function splitAddresses(text: string): string[] {
  return text
    .split(/[,;\s]+/)
    .map((s) => s.trim())
    .filter(Boolean);
}

/** The server stays the authority (services/common.py); these only catch typos early. */
export const VENUE_MAX = 300;
export const URL_MAX = 500;
export const NOTE_MAX = 1000;
export const REASON_MAX = 1000;

const mailShape = {
  senderId: z.string(),
  cc: z.string(),
  bcc: z.string(),
};

const placeShape = {
  mode: z.enum(["in_person", "virtual"]),
  venue: z.string().max(VENUE_MAX, `Use ${VENUE_MAX} characters or fewer`),
  meetingUrl: z.string().max(URL_MAX, `Use ${URL_MAX} characters or fewer`),
};

type Place = { mode: "in_person" | "virtual"; venue: string; meetingUrl: string };
type Mail = { cc: string; bcc: string };

function checkPlace(v: Place, ctx: z.RefinementCtx): void {
  if (v.mode === "in_person" && v.venue.trim() === "") {
    ctx.addIssue({ code: "custom", path: ["venue"], message: "Enter the venue" });
  }
  if (v.mode === "virtual") {
    const url = v.meetingUrl.trim();
    if (url === "") {
      ctx.addIssue({ code: "custom", path: ["meetingUrl"], message: "Enter the meeting link" });
    } else if (!/^https:\/\/\S+$/i.test(url)) {
      ctx.addIssue({
        code: "custom",
        path: ["meetingUrl"],
        message: "The link must start with https://",
      });
    }
  }
}

function checkMail(v: Mail, ctx: z.RefinementCtx): void {
  for (const field of ["cc", "bcc"] as const) {
    const bad = splitAddresses(v[field]).find((a) => !EMAIL.test(a));
    if (bad) {
      ctx.addIssue({
        code: "custom",
        path: [field],
        message: `${bad} is not a valid email address`,
      });
    }
  }
}

const wholeNumber = (label: string, min: number, max: number) =>
  z
    .string()
    .trim()
    .refine((s) => /^\d+$/.test(s), `Enter ${label} as a whole number`)
    .refine((s) => Number(s) >= min && Number(s) <= max, `${label} must be ${min} to ${max}`);

export const scheduleSchema = z
  .object({
    roundNo: z.string().min(1, "Choose the round"),
    date: z.string().min(1, "Enter the interview date"),
    time: z.string().min(1, "Enter the start time"),
    durationMinutes: wholeNumber("The length", 5, 480),
    candidateNote: z.string().max(NOTE_MAX, `Use ${NOTE_MAX} characters or fewer`),
    ...placeShape,
    ...mailShape,
  })
  .superRefine((v, ctx) => {
    checkPlace(v, ctx);
    checkMail(v, ctx);
    if (v.date && v.time && !isFutureIst(v.date, v.time)) {
      ctx.addIssue({ code: "custom", path: ["time"], message: "Choose a time in the future" });
    }
  });
export type ScheduleFormValues = z.infer<typeof scheduleSchema>;

export const bulkSchema = z
  .object({
    roundNo: z.string().min(1, "Choose the round"),
    date: z.string().min(1, "Enter the interview date"),
    firstSlot: z.string().min(1, "Enter the first slot time"),
    gapMinutes: wholeNumber("The gap", 5, 240),
    breakStart: z.string(),
    breakEnd: z.string(),
    candidateNote: z.string().max(NOTE_MAX, `Use ${NOTE_MAX} characters or fewer`),
    ...placeShape,
    ...mailShape,
  })
  .superRefine((v, ctx) => {
    checkPlace(v, ctx);
    checkMail(v, ctx);
    if (v.breakStart && !v.breakEnd) {
      ctx.addIssue({ code: "custom", path: ["breakEnd"], message: "Enter when the break ends" });
    } else if (!v.breakStart && v.breakEnd) {
      ctx.addIssue({
        code: "custom",
        path: ["breakStart"],
        message: "Enter when the break starts",
      });
    } else if (v.breakStart && v.breakEnd && minutesOf(v.breakEnd) <= minutesOf(v.breakStart)) {
      ctx.addIssue({
        code: "custom",
        path: ["breakEnd"],
        message: "The break must end after it starts",
      });
    }
  });
export type BulkFormValues = z.infer<typeof bulkSchema>;

export const rescheduleSchema = z
  .object({
    date: z.string().min(1, "Enter the interview date"),
    time: z.string().min(1, "Enter the start time"),
    durationMinutes: wholeNumber("The length", 5, 480),
    ...placeShape,
    ...mailShape,
  })
  .superRefine((v, ctx) => {
    checkPlace(v, ctx);
    checkMail(v, ctx);
    if (v.date && v.time && !isFutureIst(v.date, v.time)) {
      ctx.addIssue({ code: "custom", path: ["time"], message: "Choose a time in the future" });
    }
  });
export type RescheduleFormValues = z.infer<typeof rescheduleSchema>;

export const reasonSchema = z
  .object({
    reason: z
      .string()
      .trim()
      .min(1, "Give a short reason")
      .max(REASON_MAX, `Use ${REASON_MAX} characters or fewer`),
    ...mailShape,
  })
  .superRefine((v, ctx) => checkMail(v, ctx));
export type ReasonFormValues = z.infer<typeof reasonSchema>;

export const responseSchema = z
  .object({
    response: z.enum(["confirmed", "declined"]),
    reason: z.string().max(REASON_MAX, `Use ${REASON_MAX} characters or fewer`),
  })
  .superRefine((v, ctx) => {
    if (v.response === "declined" && v.reason.trim() === "") {
      ctx.addIssue({ code: "custom", path: ["reason"], message: "Give the reason they gave" });
    }
  });
export type ResponseFormValues = z.infer<typeof responseSchema>;
