import { z } from "zod";

export const NOTE_MAX = 2000;
export const REASON_TEXT_MIN = 3;
export const REASON_TEXT_MAX = 500;

const REASONS = ["misconduct", "fraudulent_documents", "no_show_twice", "other"] as const;
// A check, not an enum: an enum failure would stop the contact check below from running too.
const reason = z.string().refine((v) => (REASONS as readonly string[]).includes(v), {
  error: "Choose a reason.",
});
const note = z
  .string()
  .trim()
  .min(1, "Write a note for the record.")
  .max(NOTE_MAX, `Use ${NOTE_MAX} characters or fewer.`);

/** Add from the screen: at least one contact; the server normalises and validates both. */
export const addSchema = z
  .object({
    email: z.string().trim().max(254, "That email address is too long."),
    phone: z.string(),
    reason,
    note,
  })
  .refine((v) => v.email !== "" || v.phone !== "", {
    path: ["email"],
    message: "Give an email address, a phone number, or both.",
  });
export type AddFormValues = z.infer<typeof addSchema>;
export const addDefaults: AddFormValues = {
  email: "",
  phone: "",
  reason: "",
  note: "",
};

/** Add from the applicant drawer: the contact comes from the application, on the server. */
export const applicationSchema = z.object({ reason, note });
export type ApplicationFormValues = z.infer<typeof applicationSchema>;
export const applicationDefaults: ApplicationFormValues = {
  reason: "",
  note: "",
};
