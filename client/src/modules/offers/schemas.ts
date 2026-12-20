import dayjs from "dayjs";
import { z } from "zod";
import { IST } from "@/shared/utils/format";

export const REASON_MAX = 500;
export const DESIGNATION_MAX = 200;

/** Today in IST as an ISO date. */
export function todayIst(): string {
  return dayjs().tz(IST).format("YYYY-MM-DD");
}

/** Today plus seven calendar days in IST: the default accept-by date (plan "Releasing the offer"). */
export function defaultAcceptBy(): string {
  return dayjs().tz(IST).add(7, "day").format("YYYY-MM-DD");
}

export interface ReleaseFormValues {
  designation: string;
  joiningDate: string;
  acceptBy: string;
  senderId: string;
  /** A Signatories master row, or "" for the default (the sender's name). */
  signatoryId: string;
  /** Only when revising. */
  reason: string;
}

/**
 * The server stays the authority (dates, salary wording, gates); these catch the obvious early so the
 * Preview button is not wasted on a letter that cannot be made. `revising` makes the reason required.
 */
export function releaseSchema(revising: boolean) {
  return z
    .object({
      designation: z
        .string()
        .trim()
        .min(1, "Enter the designation")
        .max(DESIGNATION_MAX, `Use ${DESIGNATION_MAX} characters or fewer`),
      joiningDate: z.string().min(1, "Choose the joining date"),
      acceptBy: z.string().min(1, "Choose the accept-by date"),
      senderId: z.string(),
      signatoryId: z.string(),
      reason: revising
        ? z.string().trim().min(1, "Say why the letter is revised").max(REASON_MAX)
        : z.string(),
    })
    .superRefine((v, ctx) => {
      const today = todayIst();
      if (v.acceptBy && v.acceptBy < today)
        ctx.addIssue({
          code: "custom",
          path: ["acceptBy"],
          message: "The accept-by date cannot be in the past",
        });
      if (v.joiningDate && v.joiningDate < today)
        ctx.addIssue({
          code: "custom",
          path: ["joiningDate"],
          message: "The joining date cannot be in the past",
        });
      else if (v.joiningDate && v.acceptBy && v.joiningDate < v.acceptBy)
        ctx.addIssue({
          code: "custom",
          path: ["joiningDate"],
          message: "The joining date cannot be before the accept-by date",
        });
    });
}

export interface AcceptFormValues {
  tick: boolean;
  fullName: string;
}

/** "I accept" ticked and a typed name. The server compares the name with the application's. */
export const acceptSchema = z.object({
  tick: z.boolean().refine((v) => v, "Tick the box to accept the offer"),
  fullName: z.string().trim().min(1, "Type your full name").max(200, "Use 200 characters or fewer"),
});

export const declineSchema = z.object({
  reason: z.string().trim().max(REASON_MAX, `Use ${REASON_MAX} characters or fewer`),
});

export interface DeclineFormValues {
  reason: string;
}
