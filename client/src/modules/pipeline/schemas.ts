import { z } from "zod";

const EMAIL = /^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+$/;

/** "a@x.com, b@x.com" -> ["a@x.com","b@x.com"]; blanks dropped. */
export function splitAddresses(text: string): string[] {
  return text
    .split(/[,;\s]+/)
    .map((s) => s.trim())
    .filter(Boolean);
}

export interface RejectFormValues {
  rejectionReasonId: string;
  comment: string;
  sendEmail: boolean;
  senderId: string;
  cc: string;
  bcc: string;
}

/** Same limits as the server (services/moves.py: comment 500). The server stays the authority. */
export const rejectSchema = z
  .object({
    rejectionReasonId: z.string().min(1, "Choose a reason"),
    comment: z.string().max(500, "Use 500 characters or fewer"),
    sendEmail: z.boolean(),
    senderId: z.string(),
    cc: z.string(),
    bcc: z.string(),
  })
  .superRefine((v, ctx) => {
    if (!v.sendEmail) return;
    for (const field of ["cc", "bcc"] as const) {
      const bad = splitAddresses(v[field]).find((a) => !EMAIL.test(a));
      if (bad)
        ctx.addIssue({
          code: "custom",
          path: [field],
          message: `${bad} is not a valid email address`,
        });
    }
  });

export const RESTORE_MIN = 1;
export const UNMASK_MIN = 5;
