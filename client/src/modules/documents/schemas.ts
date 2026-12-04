import dayjs from "dayjs";
import { z } from "zod";
import { IST } from "@/shared/utils/format";
import { splitAddresses } from "@/modules/pipeline/schemas";

const EMAIL = /^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+$/;

/** Today plus seven calendar days in IST, as an ISO date (I01). */
export function defaultDueDate(): string {
  return dayjs().tz(IST).add(7, "day").format("YYYY-MM-DD");
}

export function todayIst(): string {
  return dayjs().tz(IST).format("YYYY-MM-DD");
}

export interface SendFormValues {
  senderId: string;
  cc: string;
  bcc: string;
}

export interface RequestFormValues extends SendFormValues {
  dueDate: string;
}

const sendShape = {
  senderId: z.string(),
  cc: z.string(),
  bcc: z.string(),
};

function checkCopies(v: SendFormValues, ctx: z.RefinementCtx) {
  for (const field of ["cc", "bcc"] as const) {
    const bad = splitAddresses(v[field]).find((a) => !EMAIL.test(a));
    if (bad)
      ctx.addIssue({
        code: "custom",
        path: [field],
        message: `${bad} is not a valid email address`,
      });
  }
}

export const sendSchema = z.object(sendShape).superRefine(checkCopies);

/** The server stays the authority (past due dates, CC domains); these catch the obvious early. */
export const requestSchema = z
  .object({ ...sendShape, dueDate: z.string().min(1, "Choose the last day to upload") })
  .superRefine((v, ctx) => {
    checkCopies(v, ctx);
    if (v.dueDate && v.dueDate < todayIst())
      ctx.addIssue({
        code: "custom",
        path: ["dueDate"],
        message: "The due date cannot be in the past",
      });
  });

export const REASON_MAX = 500;
